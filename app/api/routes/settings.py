"""模型密钥 / 提供商设置"""

from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import httpx

from ...config import (
    get_settings,
    load_models_file,
    save_models_file,
    is_api_key_configured,
    mask_api_key,
    get_proxy_config,
    build_proxy_url,
)
from ...aps_config import (
    load_aps_config,
    save_aps_config,
    public_aps_status,
    login_aps,
    normalize_aps_base_url,
)

router = APIRouter(prefix="/v1", tags=["Settings"])

CATALOG = {
    "deepseek": {
        "label": "DeepSeek",
        "group": "cn",
        "description": "DeepSeek 官方 OpenAI 兼容接口。",
        "base_url": "https://api.deepseek.com",
        "console_url": "https://platform.deepseek.com/api_keys",
        "console_label": "打开 DeepSeek 创建 Key",
        "key_placeholder": "粘贴 sk-…",
        "models": [
            {"id": "deepseek-chat", "model": "deepseek-chat", "display_name": "DeepSeek Chat", "context_length": 128000},
            {"id": "deepseek-reasoner", "model": "deepseek-reasoner", "display_name": "DeepSeek Reasoner", "context_length": 128000},
        ],
    },
    "doubao": {
        "label": "豆包 / 火山方舟",
        "group": "cn",
        "description": "字节跳动豆包，走火山引擎方舟 OpenAI 兼容接口。",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "console_url": "https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey",
        "console_label": "打开火山方舟创建 Key",
        "key_placeholder": "粘贴火山方舟 API Key",
        "models": [
            {"id": "doubao-seed-1.6", "model": "doubao-seed-1-6", "display_name": "豆包 Seed 1.6", "context_length": 256000},
            {"id": "doubao-seed-1.6-flash", "model": "doubao-seed-1-6-flash", "display_name": "豆包 Seed 1.6 Flash", "context_length": 256000},
            {"id": "doubao-seed-1.6-thinking", "model": "doubao-seed-1-6-thinking", "display_name": "豆包 Seed 1.6 Thinking", "context_length": 256000},
        ],
    },
    "qwen": {
        "label": "通义千问",
        "group": "cn",
        "description": "阿里云百炼 DashScope OpenAI 兼容接口。",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "console_url": "https://bailian.console.aliyun.com/?tab=model#/api-key",
        "console_label": "打开阿里云百炼创建 Key",
        "key_placeholder": "粘贴 sk-…",
        "models": [
            {"id": "qwen-plus", "model": "qwen-plus", "display_name": "千问 Plus", "context_length": 131072},
            {"id": "qwen-turbo", "model": "qwen-turbo", "display_name": "千问 Turbo", "context_length": 131072},
            {"id": "qwen-max", "model": "qwen-max", "display_name": "千问 Max", "context_length": 32768},
            {"id": "qwen-long", "model": "qwen-long", "display_name": "千问 Long", "context_length": 10000000},
        ],
    },
    "moonshot": {
        "label": "Kimi / 月之暗面",
        "group": "cn",
        "description": "Moonshot Kimi OpenAI 兼容接口。",
        "base_url": "https://api.moonshot.cn/v1",
        "console_url": "https://platform.moonshot.cn/console/api-keys",
        "console_label": "打开 Moonshot 创建 Key",
        "key_placeholder": "粘贴 sk-…",
        "models": [
            {"id": "kimi-k2", "model": "kimi-k2-0711-preview", "display_name": "Kimi K2", "context_length": 131072},
            {"id": "moonshot-v1-auto", "model": "moonshot-v1-auto", "display_name": "Kimi Auto", "context_length": 131072},
        ],
    },
    "zhipu": {
        "label": "智谱 GLM",
        "group": "cn",
        "description": "智谱 BigModel OpenAI 兼容接口。",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "console_url": "https://open.bigmodel.cn/usercenter/apikeys",
        "console_label": "打开智谱创建 Key",
        "key_placeholder": "粘贴 API Key",
        "models": [
            {"id": "glm-4-flash", "model": "glm-4-flash", "display_name": "GLM-4 Flash", "context_length": 128000},
            {"id": "glm-4-plus", "model": "glm-4-plus", "display_name": "GLM-4 Plus", "context_length": 128000},
        ],
    },
    "google": {
        "label": "Google Gemini",
        "group": "intl",
        "description": "用 Google 账号登录 AI Studio，创建 Gemini API Key。访问通常需要代理。",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "console_url": "https://aistudio.google.com/apikey",
        "console_label": "用 Google 账号打开 AI Studio",
        "key_placeholder": "粘贴 AIza… 或 Gemini Key",
        "models": [
            {"id": "gemini-3.6-flash", "model": "gemini-3.6-flash", "display_name": "Gemini 3.6 Flash", "context_length": 1048576},
            {"id": "gemini-3.5-flash", "model": "gemini-3.5-flash", "display_name": "Gemini 3.5 Flash", "context_length": 1048576},
            {"id": "gemini-3-flash", "model": "gemini-3-flash", "display_name": "Gemini 3 Flash", "context_length": 1048576},
            {"id": "gemini-3.5-flash-lite", "model": "gemini-3.5-flash-lite", "display_name": "Gemini 3.5 Flash-Lite", "context_length": 1048576},
        ],
    },
    "openai": {
        "label": "OpenAI / ChatGPT",
        "group": "intl",
        "description": "这是 API 密钥，不是 ChatGPT 网页登录态。访问通常需要代理。",
        "base_url": "https://api.openai.com/v1",
        "console_url": "https://platform.openai.com/api-keys",
        "console_label": "打开 OpenAI 创建 Key",
        "key_placeholder": "粘贴 sk-…",
        "models": [
            {"id": "gpt-4o", "model": "gpt-4o", "display_name": "GPT-4o", "context_length": 128000},
            {"id": "gpt-4o-mini", "model": "gpt-4o-mini", "display_name": "GPT-4o mini", "context_length": 128000},
            {"id": "gpt-4.1", "model": "gpt-4.1", "display_name": "GPT-4.1", "context_length": 1047576},
            {"id": "o4-mini", "model": "o4-mini", "display_name": "o4-mini", "context_length": 200000},
        ],
    },
}

PROVIDER_GROUPS = [
    {"id": "cn", "label": "国内模型"},
    {"id": "intl", "label": "国际模型"},
]


class ProxySettings(BaseModel):
    enabled: bool = False
    protocol: str = Field("http", description="http / https / socks5")
    host: str = "host.docker.internal"
    port: int = Field(7890, ge=1, le=65535)


class ApsSettings(BaseModel):
    base_url: Optional[str] = Field(None, description="APS 网站根地址")
    username: Optional[str] = None
    password: Optional[str] = Field(None, description="留空表示不改")


class SettingsUpdate(BaseModel):
    openai_api_key: Optional[str] = Field(None, description="留空表示不改")
    google_api_key: Optional[str] = Field(None, description="留空表示不改")
    provider_keys: Optional[dict[str, str]] = Field(
        None, description="厂商 API Key，key 为 vendor id"
    )
    default_model: Optional[str] = None
    proxy: Optional[ProxySettings] = None
    aps: Optional[ApsSettings] = None


class ProviderTestRequest(BaseModel):
    api_key: Optional[str] = Field(None, description="留空则用已保存的 Key")


def _provider_key(data: dict, vendor: str) -> Optional[str]:
    providers = data.get("providers") or {}
    stored = (providers.get(vendor) or {}).get("api_key")
    if is_api_key_configured(stored):
        return stored
    models = data.get("models") or {}
    for spec in CATALOG[vendor]["models"]:
        cfg = models.get(spec["id"]) or {}
        key = cfg.get("api_key")
        if is_api_key_configured(key):
            return key
    return None


def _apply_catalog(data: dict, vendor: str, api_key: str) -> None:
    meta = CATALOG[vendor]
    providers = data.setdefault("providers", {})
    providers[vendor] = {
        "api_key": api_key,
        "base_url": meta["base_url"],
    }
    models = data.setdefault("models", {})
    wanted = {spec["id"] for spec in meta["models"]}
    for spec in meta["models"]:
        models[spec["id"]] = {
            "provider": "openai",
            "vendor": vendor,
            "model": spec["model"],
            "base_url": meta["base_url"],
            "api_key": api_key,
            "display_name": spec["display_name"],
            "context_length": spec["context_length"],
        }
    for mid in list(models):
        if models[mid].get("vendor") == vendor and mid not in wanted:
            del models[mid]


def sync_provider_catalogs(data: dict) -> bool:
    """已配置密钥的提供商，同步到当前模型目录（去掉已下线模型）。"""
    changed = False
    models = data.setdefault("models", {})
    for vendor, meta in CATALOG.items():
        key = _provider_key(data, vendor)
        if not is_api_key_configured(key):
            continue
        wanted = {spec["id"] for spec in meta["models"]}
        existing = {mid for mid, cfg in models.items() if cfg.get("vendor") == vendor}
        if existing != wanted:
            _apply_catalog(data, vendor, key)
            changed = True
    default = data.get("default_model")
    default_cfg = models.get(default) or {}
    if not is_api_key_configured(default_cfg.get("api_key")):
        for mid, cfg in models.items():
            if is_api_key_configured(cfg.get("api_key")):
                data["default_model"] = mid
                changed = True
                break
    return changed


@router.get("/settings")
async def get_llm_settings():
    data = load_models_file()
    if sync_provider_catalogs(data):
        save_models_file(data)
        data = load_models_file()
    settings = get_settings()
    providers = {}
    for vendor, meta in CATALOG.items():
        key = _provider_key(data, vendor)
        providers[vendor] = {
            "id": vendor,
            "label": meta["label"],
            "group": meta.get("group") or "cn",
            "description": meta.get("description") or "",
            "console_url": meta["console_url"],
            "console_label": meta.get("console_label") or "打开控制台",
            "key_placeholder": meta.get("key_placeholder") or "粘贴 API Key",
            "configured": is_api_key_configured(key),
            "key_hint": mask_api_key(key),
            "models": [m["display_name"] for m in meta["models"]],
        }
    return {
        "default_model": data.get("default_model") or settings.llm_default_model,
        "providers": providers,
        "provider_groups": PROVIDER_GROUPS,
        "proxy": get_proxy_config(),
        "aps": public_aps_status(),
        "note": "每个厂商填入 API Key 后点「测试」，通过即写入并出现在侧栏模型列表。APS 与 CLI 共用配置文件。",
    }


@router.put("/settings")
async def update_llm_settings(body: SettingsUpdate):
    data = load_models_file()
    changed = False

    keys: dict[str, str] = {}
    if body.provider_keys:
        keys.update(body.provider_keys)
    if (body.openai_api_key or "").strip():
        keys["openai"] = body.openai_api_key.strip()
    if (body.google_api_key or "").strip():
        keys["google"] = body.google_api_key.strip()
    for vendor, raw_key in keys.items():
        api_key = (raw_key or "").strip()
        if not api_key:
            continue
        if vendor not in CATALOG:
            raise HTTPException(status_code=400, detail=f"不支持的模型厂商：{vendor}")
        _apply_catalog(data, vendor, api_key)
        changed = True
    if body.default_model:
        if body.default_model not in (data.get("models") or {}):
            raise HTTPException(status_code=400, detail="default_model 不在已配置模型中")
        data["default_model"] = body.default_model
        changed = True
    if body.proxy is not None:
        protocol = (body.proxy.protocol or "http").lower()
        if protocol not in ("http", "https", "socks5"):
            raise HTTPException(status_code=400, detail="代理协议只支持 http / https / socks5")
        host = (body.proxy.host or "").strip()
        if body.proxy.enabled and not host:
            raise HTTPException(status_code=400, detail="启用代理时必须填写主机")
        data["proxy"] = {
            "enabled": bool(body.proxy.enabled),
            "protocol": protocol,
            "host": host or "host.docker.internal",
            "port": body.proxy.port,
        }
        changed = True
    if body.aps is not None:
        updates = {}
        if body.aps.base_url is not None:
            updates["base_url"] = normalize_aps_base_url(body.aps.base_url)
        if body.aps.username is not None:
            updates["username"] = body.aps.username.strip()
        if body.aps.password:
            updates["password"] = body.aps.password
            updates["remember"] = True
        if updates:
            save_aps_config(updates)
            changed = True

    if not changed:
        raise HTTPException(status_code=400, detail="没有需要保存的变更")

    models = data.get("models") or {}
    default = data.get("default_model")
    if default not in models:
        configured = [
            mid for mid, cfg in models.items()
            if is_api_key_configured(cfg.get("api_key"))
        ]
        if configured:
            data["default_model"] = configured[0]

    save_models_file(data)

    result = await get_llm_settings()
    warnings: list[str] = []
    if body.aps is not None and body.aps.password:
        cfg = load_aps_config()
        if cfg.get("base_url") and cfg.get("username") and cfg.get("password"):
            try:
                await login_aps(cfg["base_url"], cfg["username"], cfg["password"])
            except Exception as exc:
                warnings.append(f"APS 配置已写入，但登录失败：{exc}")
    if warnings:
        result["warnings"] = warnings
    return result


def _provider_error_text(payload: object, fallback: str) -> str:
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("msg") or fallback)
        if isinstance(err, str) and err.strip():
            return err
        for key in ("message", "msg", "detail"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return fallback


async def _probe_provider(vendor: str, api_key: str) -> str:
    meta = CATALOG[vendor]
    base_url = str(meta["base_url"]).rstrip("/")
    model_name = meta["models"][0]["model"]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    proxy = get_proxy_url() if vendor in ("google", "openai") else None
    timeout = httpx.Timeout(20.0)
    async with httpx.AsyncClient(proxy=proxy, timeout=timeout, follow_redirects=True) as client:
        models_res = await client.get(f"{base_url}/models", headers=headers)
        body: object = {}
        try:
            body = models_res.json() if models_res.content else {}
        except Exception:
            body = {}
        if models_res.status_code < 400 and not (isinstance(body, dict) and body.get("error")):
            items = body.get("data") if isinstance(body, dict) else None
            count = len(items) if isinstance(items, list) else 0
            return f"{meta['label']} 密钥有效" + (f"，接口返回 {count} 个模型" if count else "")
        chat_res = await client.post(
            f"{base_url}/chat/completions",
            headers=headers,
            json={
                "model": model_name,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 8,
                "stream": False,
            },
        )
        payload: object = {}
        try:
            payload = chat_res.json() if chat_res.content else {}
        except Exception:
            payload = {}
        if chat_res.status_code < 400 and not (isinstance(payload, dict) and payload.get("error")):
            return f"{meta['label']} 密钥有效，已测通对话接口"
        detail = _provider_error_text(
            payload,
            f"HTTP {chat_res.status_code or models_res.status_code}",
        )
        raise HTTPException(status_code=400, detail=f"{meta['label']} 测试失败：{detail}")


@router.post("/settings/providers/{vendor}/test")
async def test_provider(vendor: str, body: Optional[ProviderTestRequest] = None):
    """用表单或已保存的 Key 探测厂商接口，通过后写入模型目录。"""
    if vendor not in CATALOG:
        raise HTTPException(status_code=400, detail=f"不支持的模型厂商：{vendor}")
    typed = ((body.api_key if body else None) or "").strip()
    saved = _provider_key(load_models_file(), vendor) or ""
    api_key = typed or saved
    if not is_api_key_configured(api_key):
        raise HTTPException(status_code=400, detail="请先填写 API Key")
    try:
        message = await _probe_provider(vendor, api_key)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"{CATALOG[vendor]['label']} 无法连接：{exc}",
        ) from exc
    data = load_models_file()
    _apply_catalog(data, vendor, api_key)
    models = data.get("models") or {}
    default = data.get("default_model")
    if default not in models or not is_api_key_configured((models.get(default) or {}).get("api_key")):
        data["default_model"] = CATALOG[vendor]["models"][0]["id"]
    save_models_file(data)
    result = await get_llm_settings()
    result["ok"] = True
    result["message"] = message + "，已写入侧栏模型列表"
    return result


@router.post("/settings/proxy/test")
async def test_proxy(body: Optional[ProxySettings] = None):
    """用当前表单或已保存配置探测 Google 连通性"""
    cfg = body or ProxySettings(**get_proxy_config())
    proxy_url = build_proxy_url(
        protocol=cfg.protocol,
        host=cfg.host,
        port=cfg.port,
        enabled=True,
    )
    if not proxy_url:
        raise HTTPException(status_code=400, detail="请填写完整的代理主机和端口")
    try:
        async with httpx.AsyncClient(proxy=proxy_url, timeout=8.0, follow_redirects=True) as client:
            response = await client.get("https://www.google.com/generate_204")
        ok = response.status_code in (204, 200)
        return {
            "ok": ok,
            "proxy": f"{cfg.protocol}://{cfg.host}:{cfg.port}",
            "status_code": response.status_code,
            "message": "代理可用，已访问到 Google" if ok else f"代理有响应但状态码 {response.status_code}",
        }
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"代理不可用（{cfg.protocol}://{cfg.host}:{cfg.port}）：{exc}",
        ) from exc


@router.post("/settings/aps/test")
async def test_aps_login(body: Optional[ApsSettings] = None):
    """用表单或已保存配置登录 APS"""
    cfg = load_aps_config()
    base_url = normalize_aps_base_url(
        (body.base_url if body else None) or cfg.get("base_url") or ""
    )
    username = ((body.username if body else None) or cfg.get("username") or "").strip()
    password = ((body.password if body else None) or cfg.get("password") or "").strip()
    missing = []
    if not base_url:
        missing.append("网站地址")
    if not username:
        missing.append("账号")
    if not password:
        missing.append("密码")
    if missing:
        raise HTTPException(status_code=400, detail="请填写 " + "、".join(missing))
    try:
        status = await login_aps(base_url, username, password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "message": "APS 登录成功", "aps": status}
