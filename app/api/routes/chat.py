"""OpenAI 兼容的 Chat Completions 端点"""

import asyncio
import uuid
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from loguru import logger

from ...schemas.extended_request import ExtendedChatRequest
from ...schemas.openai_types import ChatMessage
from ...core.agent import get_agent_service
from ...session.store import get_session_store, title_from_text
from ...config import (
    get_settings,
    get_models_config,
    is_api_key_configured,
    load_models_file,
    save_models_file,
)
from ...llm import get_llm
from .settings import sync_provider_catalogs

router = APIRouter(prefix="/v1", tags=["Chat"])


_QUOTA_HINTS = (
    "insufficient_quota",
    "insufficient balance",
    "quota exceeded",
    "exceeded your current quota",
    "resource_exhausted",
    "payment required",
    "arrearage",
    "余额不足",
    "额度不足",
    "额度已用完",
    "额度用完",
    "欠费",
    "账户余额",
    "billing hard limit",
)


def _is_quota_error(text: str) -> bool:
    lowered = text.lower()
    if any(hint in lowered for hint in _QUOTA_HINTS):
        return True
    if "402" in text:
        return True
    if "429" in text and "invalid_argument" not in lowered:
        return True
    return False


def _quota_notice(text: str) -> str:
    lowered = text.lower()
    if "gemini" in lowered or "generativelanguage.googleapis.com" in lowered:
        return (
            "当前 Gemini 的 Token / 调用额度已用完。"
            "请到右上角设置里改用 DeepSeek / 千问 / 豆包，或等额度恢复后再试。"
        )
    return (
        "当前模型的 Token / 调用额度已用完。"
        "请到右上角设置里更换其他已配置的模型，或等额度恢复后再试。"
    )


def _public_llm_error(exc: Exception) -> str:
    text = str(exc)
    lowered = text.lower()
    if "401" in text or "无效的令牌" in text or "authentication" in lowered:
        return (
            "当前模型令牌无效。"
            "ecnu-max 仍是占位密钥；请改选已配置的 Gemini，或在设置里填写有效 API Key。"
        )
    if "thought_signature" in lowered:
        return (
            "当前 Gemini 模型在连续调用工具时需要 thought_signature。"
            "请刷新后再试一次；若仍失败，可改用 DeepSeek / 千问 / 豆包。"
        )
    if "recursion limit" in lowered or "graph_recursion_limit" in lowered:
        return (
            "这次任务调用工具次数过多，没能在限制内完成。"
            "请把问题拆成「先查型号」「再下单」「再排程评估」，或说明只要查询、先不要排产。"
        )
    if _is_quota_error(text):
        return _quota_notice(text)
    return text


async def _refine_session_title(
    session_id: str,
    model: str,
    user_text: str,
    assistant_text: str,
) -> None:
    store = get_session_store()
    if not await store.needs_title_refine(session_id):
        return
    try:
        llm = get_llm(model, temperature=0.2)
        prompt = (
            "把下面对话总结成不超过16个字的中文标题。"
            "只输出标题，不要引号、解释或标点堆砌。\n"
            f"用户：{(user_text or '')[:180]}\n"
            f"助手：{(assistant_text or '')[:180]}"
        )
        raw = await llm.invoke([{"role": "user", "content": prompt}])
        if not isinstance(raw, str):
            raw = str(raw or "")
        title = raw.strip().splitlines()[0].strip(" \"'“”")
        if title:
            await store.set_title(session_id, title, refined=True)
    except Exception as e:
        logger.warning(f"会话标题生成失败: {e}")


@router.get("/models")
async def list_models():
    """列出可用模型（不返回 api_key）"""
    settings = get_settings()
    file_data = load_models_file()
    if sync_provider_catalogs(file_data):
        save_models_file(file_data)
        file_data = load_models_file()
    models = get_models_config()
    data = []
    for model_id, cfg in models.items():
        data.append({
            "id": model_id,
            "object": "model",
            "display_name": cfg.get("display_name") or model_id,
            "provider": cfg.get("provider"),
            "vendor": cfg.get("vendor"),
            "context_length": cfg.get("context_length"),
            "configured": is_api_key_configured(cfg.get("api_key")),
        })
    default = file_data.get("default_model") or settings.llm_default_model
    default_cfg = models.get(default) or {}
    if not is_api_key_configured(default_cfg.get("api_key")):
        default = next((item["id"] for item in data if item["configured"]), default)
    return {
        "object": "list",
        "default": default,
        "data": data,
    }


@router.post("/chat/completions")
async def chat_completions(request: ExtendedChatRequest):
    """OpenAI 兼容的聊天补全 API

    支持 session_id 维护多轮对话上下文。
    """
    session_id = request.session_id
    store = get_session_store()

    messages = list(request.messages)
    user_msg = next((m for m in reversed(request.messages) if m.role == "user"), None)
    if session_id and user_msg and user_msg.content:
        await store.touch(session_id, title=title_from_text(user_msg.content))

    if session_id:
        history = await store.get_messages(session_id)
        if history:
            system_msgs = [m for m in messages if m.role == "system"]
            user_msgs = [m for m in messages if m.role != "system"]
            messages = system_msgs + history + user_msgs

    agent_service = await get_agent_service()

    patched = request.model_copy(update={"messages": messages})

    try:
        result = await agent_service.chat(patched)
    except Exception as e:
        logger.error(f"chat 失败: {e}")
        msg = _public_llm_error(e)
        if session_id and user_msg and user_msg.content:
            await store.append_messages(
                session_id,
                [user_msg, ChatMessage(role="assistant", content=msg)],
            )
        raise HTTPException(
            status_code=429 if _is_quota_error(str(e)) else 500,
            detail=msg,
        )

    if request.stream:
        async def _stream_and_save():
            collected: list[str] = []
            try:
                async for chunk in result:
                    if chunk.startswith("data: ") and not chunk.startswith("data: [DONE]"):
                        import json as _json
                        try:
                            payload = _json.loads(chunk[len("data: "):])
                            delta_content = (
                                payload.get("choices", [{}])[0]
                                .get("delta", {})
                                .get("content")
                            )
                            if delta_content:
                                collected.append(delta_content)
                        except (_json.JSONDecodeError, IndexError, KeyError):
                            pass
                    yield chunk
            except Exception as e:
                logger.error(f"stream 失败: {e}")
                import json as _json
                msg = _public_llm_error(e)
                yield (
                    "data: "
                    + _json.dumps(
                        {"error": {"message": msg, "type": "llm_error"}},
                        ensure_ascii=False,
                    )
                    + "\n\n"
                )
                yield "data: [DONE]\n\n"
                if session_id:
                    user_msg = next(
                        (m for m in reversed(request.messages) if m.role == "user"),
                        None,
                    )
                    save_msgs: list[ChatMessage] = []
                    if user_msg:
                        save_msgs.append(user_msg)
                    body = "".join(collected)
                    assistant = (body + "\n\n" + msg).strip() if body else msg
                    save_msgs.append(ChatMessage(role="assistant", content=assistant))
                    await store.append_messages(session_id, save_msgs)
                return

            if session_id:
                user_msg = next(
                    (m for m in reversed(request.messages) if m.role == "user"),
                    None,
                )
                save_msgs: list[ChatMessage] = []
                if user_msg:
                    save_msgs.append(user_msg)
                if collected:
                    save_msgs.append(
                        ChatMessage(role="assistant", content="".join(collected))
                    )
                if save_msgs:
                    await store.append_messages(session_id, save_msgs)
                    if collected:
                        asyncio.create_task(
                            _refine_session_title(
                                session_id,
                                request.model,
                                user_msg.content if user_msg else "",
                                "".join(collected),
                            )
                        )

        return StreamingResponse(
            _stream_and_save(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    else:
        if session_id:
            user_msg = next(
                (m for m in reversed(request.messages) if m.role == "user"),
                None,
            )
            save_msgs: list[ChatMessage] = []
            if user_msg:
                save_msgs.append(user_msg)
            assistant_content = (
                result.choices[0].message.content if result.choices else ""
            )
            if assistant_content:
                save_msgs.append(
                    ChatMessage(role="assistant", content=assistant_content)
                )
            if save_msgs:
                await store.append_messages(session_id, save_msgs)
                if assistant_content:
                    asyncio.create_task(
                        _refine_session_title(
                            session_id,
                            request.model,
                            user_msg.content if user_msg else "",
                            assistant_content,
                        )
                    )
        return result
