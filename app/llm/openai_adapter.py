"""OpenAI LLM适配器"""

from __future__ import annotations

import contextvars
import json
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx
import langchain_openai.chat_models.base as openai_base
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from .base import BaseLLMAdapter

_SKIP_THOUGHT_SIGNATURE = "skip_thought_signature_validator"
_GOOGLE_THOUGHTS = contextvars.ContextVar("diagent_google_thoughts", default=False)

_orig_convert_message_to_dict = openai_base._convert_message_to_dict


def _is_google_endpoint(base_url: Optional[str], vendor: str = "") -> bool:
    blob = f"{vendor} {base_url or ''}".lower()
    return "google" in blob or "googleapis.com" in blob or "gemini" in blob


def _ensure_tool_call_signature(tool_call: dict[str, Any]) -> None:
    extra = tool_call.get("extra_content")
    google = extra.get("google") if isinstance(extra, dict) else None
    if isinstance(google, dict) and google.get("thought_signature"):
        return
    tool_call["extra_content"] = {
        "google": {"thought_signature": _SKIP_THOUGHT_SIGNATURE}
    }


def _patched_convert_message_to_dict(message: Any, api: str = "chat/completions") -> dict:
    data = _orig_convert_message_to_dict(message, api=api)
    if _GOOGLE_THOUGHTS.get() and isinstance(data, dict):
        for tool_call in data.get("tool_calls") or []:
            if isinstance(tool_call, dict):
                _ensure_tool_call_signature(tool_call)
    return data


openai_base._convert_message_to_dict = _patched_convert_message_to_dict


def _inject_payload_signatures(payload: dict[str, Any]) -> dict[str, Any]:
    for msg in payload.get("messages") or []:
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        for tool_call in msg.get("tool_calls") or []:
            if isinstance(tool_call, dict):
                _ensure_tool_call_signature(tool_call)
    return payload


def _inject_request_signatures(request: httpx.Request) -> httpx.Request:
    if request.method.upper() != "POST":
        return request
    if "chat/completions" not in str(request.url):
        return request
    try:
        body = json.loads(request.content)
    except Exception:
        return request
    if not isinstance(body, dict):
        return request
    before = json.dumps(body, sort_keys=True)
    _inject_payload_signatures(body)
    after = json.dumps(body, sort_keys=True)
    if before == after:
        return request
    content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = request.headers.copy()
    headers["content-length"] = str(len(content))
    return httpx.Request(
        method=request.method,
        url=request.url,
        headers=headers,
        content=content,
        extensions=request.extensions,
    )


class _ThoughtSignatureTransport(httpx.BaseTransport):
    def __init__(self, wrapped: httpx.BaseTransport):
        self._wrapped = wrapped

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self._wrapped.handle_request(_inject_request_signatures(request))


class _AsyncThoughtSignatureTransport(httpx.AsyncBaseTransport):
    def __init__(self, wrapped: httpx.AsyncBaseTransport):
        self._wrapped = wrapped

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._wrapped.handle_async_request(
            _inject_request_signatures(request)
        )


def _wrap_sync_client(client: httpx.Client) -> httpx.Client:
    client._transport = _ThoughtSignatureTransport(client._transport)
    mounts = getattr(client, "_mounts", None) or {}
    client._mounts = {
        key: _ThoughtSignatureTransport(transport)
        if not isinstance(transport, _ThoughtSignatureTransport)
        else transport
        for key, transport in mounts.items()
    }
    return client


def _wrap_async_client(client: httpx.AsyncClient) -> httpx.AsyncClient:
    client._transport = _AsyncThoughtSignatureTransport(client._transport)
    mounts = getattr(client, "_mounts", None) or {}
    client._mounts = {
        key: _AsyncThoughtSignatureTransport(transport)
        if not isinstance(transport, _AsyncThoughtSignatureTransport)
        else transport
        for key, transport in mounts.items()
    }
    return client


class GeminiCompatibleChatOpenAI(ChatOpenAI):
    """ChatOpenAI that echoes Gemini thought signatures on tool-call turns."""

    def _get_request_payload(
        self,
        input_: Any,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> dict:
        token = _GOOGLE_THOUGHTS.set(True)
        try:
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        finally:
            _GOOGLE_THOUGHTS.reset(token)
        if isinstance(payload, dict):
            _inject_payload_signatures(payload)
        return payload


class OpenAIAdapter(BaseLLMAdapter):
    """OpenAI适配器"""

    def __init__(
        self,
        model_name: str,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        proxy: Optional[str] = None,
        vendor: str = "",
        **kwargs,
    ):
        kwargs.pop("proxy", None)
        kwargs.pop("vendor", None)
        super().__init__(model_name, **kwargs)
        self.api_key = api_key
        self.base_url = base_url
        self.proxy = proxy
        self.vendor = vendor or ""
        self._client = None
        self._http_client = None
        self._http_async_client = None

    @property
    def client(self) -> BaseChatModel:
        if self._client is None:
            google = _is_google_endpoint(self.base_url, self.vendor)
            init_kwargs: dict[str, Any] = {"model": self.model_name, **self.kwargs}
            if self.api_key:
                init_kwargs["openai_api_key"] = self.api_key
            if self.base_url:
                init_kwargs["openai_api_base"] = self.base_url
            client_kwargs: dict[str, Any] = {"timeout": 60.0}
            if self.proxy:
                client_kwargs["proxy"] = self.proxy
            if google or self.proxy:
                self._http_client = httpx.Client(**client_kwargs)
                self._http_async_client = httpx.AsyncClient(**client_kwargs)
                if google:
                    self._http_client = _wrap_sync_client(self._http_client)
                    self._http_async_client = _wrap_async_client(self._http_async_client)
                init_kwargs["http_client"] = self._http_client
                init_kwargs["http_async_client"] = self._http_async_client
            chat_cls = GeminiCompatibleChatOpenAI if google else ChatOpenAI
            self._client = chat_cls(**init_kwargs)
            object.__setattr__(self._client, "model_provider", "openai")
        return self._client

    async def invoke(
        self,
        messages: List[Dict[str, Any]],
        **kwargs,
    ) -> str:
        lc_messages = self._convert_messages(messages)
        response = await self.client.ainvoke(lc_messages, **kwargs)
        return response.content

    async def stream(
        self,
        messages: List[Dict[str, Any]],
        **kwargs,
    ) -> AsyncGenerator[str, None]:
        lc_messages = self._convert_messages(messages)
        async for chunk in self.client.astream(lc_messages, **kwargs):
            if chunk.content:
                yield chunk.content
