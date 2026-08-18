"""APS 网站登录配置（与 aps CLI 共用 ~/.aps/config.json）"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse, urlunparse

import httpx
from loguru import logger

from .config import get_settings

_MD5_HEX = re.compile(r"^[a-fA-F0-9]{32}$")


def normalize_aps_password(password: str) -> str:
    """APS 前端用 CryptoJS.MD5 后再提交；已是 32 位 hex 则不再哈希。"""
    raw = (password or "").strip()
    if not raw:
        return raw
    if _MD5_HEX.fullmatch(raw):
        return raw.lower()
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def normalize_aps_base_url(base_url: str) -> str:
    """APS 根地址只用协议+主机，去掉 /diagent 等路径。"""
    raw = (base_url or "").strip()
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    elif "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    return urlunparse((parsed.scheme, parsed.netloc, "", "", "", "")).rstrip("/")


def aps_token_url(base_url: str) -> str:
    origin = normalize_aps_base_url(base_url)
    if not origin:
        raise RuntimeError("未填写 APS 网站根地址")
    return f"{origin}/api/auth/oauth/token"


def get_workspace_root() -> Path:
    settings = get_settings()
    raw = (settings.agent_workspace or "workspace").strip()
    path = Path(raw)
    if path.is_absolute():
        return path.resolve()
    return (Path(__file__).resolve().parent.parent / path).resolve()


def aps_config_path() -> Path:
    env = (os.environ.get("APS_CONFIG") or "").strip()
    if env:
        return Path(env)
    workspace = get_workspace_root() / "aps.json"
    home = Path.home() / ".aps" / "config.json"
    # 容器内优先用挂载的 ~/.aps，没有则写到 workspace
    if home.parent.exists() or Path("/root/.aps").exists():
        return Path("/root/.aps/config.json") if Path("/root/.aps").exists() else home
    return workspace


def load_aps_config() -> dict[str, Any]:
    path = aps_config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_aps_config(updates: dict[str, Any]) -> dict[str, Any]:
    path = aps_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    current = load_aps_config()
    for key, value in updates.items():
        if value is None:
            continue
        current[key] = value
    path.write_text(
        json.dumps(current, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    # 同步一份到 workspace，方便在项目目录里看到
    workspace_copy = get_workspace_root() / "aps.json"
    if path.resolve() != workspace_copy.resolve():
        try:
            workspace_copy.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        except Exception:
            pass
    return current


def public_aps_status(cfg: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    cfg = cfg if cfg is not None else load_aps_config()
    password = (cfg.get("password") or "").strip()
    base_url = normalize_aps_base_url(cfg.get("base_url") or "")
    username = cfg.get("username") or ""
    return {
        "base_url": base_url,
        "username": username,
        "password_set": bool(password),
        "remember": bool(cfg.get("remember")),
        "logged_in": bool(cfg.get("access_token")),
        "configured": bool(base_url and username and password),
        "config_path": str(aps_config_path()),
    }


async def login_aps(
    base_url: str,
    username: str,
    password: str,
) -> dict[str, Any]:
    url = normalize_aps_base_url(base_url)
    token_url = aps_token_url(url)
    hashed = normalize_aps_password(password)
    async with httpx.AsyncClient(
        timeout=15.0,
        follow_redirects=True,
        verify=False,
    ) as client:
        response = await client.post(
            token_url,
            json={
                "username": username,
                "password": hashed,
                "grant_type": "password",
            },
        )
    content_type = (response.headers.get("content-type") or "").lower()
    try:
        data = response.json()
    except Exception as exc:
        snippet = (response.text or "").strip().replace("\n", " ")[:180]
        raise RuntimeError(
            f"APS 登录失败 HTTP {response.status_code}：未返回 JSON（{content_type or 'unknown'}）。"
            f"请求 {token_url}。{(' 响应：' + snippet) if snippet else ''}"
        ) from exc
    if response.status_code >= 400:
        message = ""
        if isinstance(data, dict):
            message = str(data.get("message") or data.get("error_description") or data.get("error") or data)
        else:
            message = str(data)
        raise RuntimeError(f"APS 登录失败 HTTP {response.status_code}：{message}")
    if isinstance(data, dict) and data.get("code", 0) != 0:
        raise RuntimeError(
            f"APS 登录失败：{data.get('message') or data.get('code')}"
        )
    result = (data.get("result") if isinstance(data, dict) else None) or {}
    token = result.get("access_token")
    if not token:
        raise RuntimeError(f"APS 登录未返回 token: {data}")
    expires_in = int(result.get("expires_in") or 0)
    now = time.time()
    logger.info("APS 登录成功 user={} base_url={}", username, url)
    save_aps_config({
        "base_url": url,
        "username": username,
        "password": hashed,
        "remember": True,
        "access_token": token,
        "refresh_token": result.get("refresh_token"),
        "user_id": result.get("user_id"),
        "expires_in": expires_in,
        "expires_at": (now + expires_in) if expires_in > 0 else None,
        "token_obtained_at": now,
    })
    return public_aps_status()
