"""去掉模型把工具调用泄漏成正文的标记（DeepSeek DSML 等）。"""

from __future__ import annotations

_MARKERS = (
    "<｜｜DSML",
    "<|DSML",
    "<｜DSML",
    "<|tool_calls",
    "<|tool_call",
    "<｜tool▁calls",
    "<｜tool_calls",
    "<|redacted_tool_call",
)


def _marker_index(text: str) -> int | None:
    found: int | None = None
    for marker in _MARKERS:
        idx = text.find(marker)
        if idx >= 0:
            found = idx if found is None else min(found, idx)
    lower = text.lower()
    for token in ("dsml｜｜tool_calls", "dsml|tool_calls"):
        idx = lower.find(token)
        if idx >= 0:
            start = text.rfind("<", 0, idx)
            pos = start if start >= 0 else idx
            found = pos if found is None else min(found, pos)
    return found


def strip_leaked_tool_markup(text: str) -> str:
    if not text:
        return text
    cut = _marker_index(text)
    if cut is None:
        return text
    return text[:cut].rstrip()


class ToolMarkupSanitizer:
    """流式过滤：从第一个泄漏的工具标记起丢弃后续内容。"""

    def __init__(self) -> None:
        self._buf = ""
        self._drop = False

    def feed(self, chunk: str) -> str:
        if not chunk or self._drop:
            if chunk:
                self._drop = True
            return ""
        self._buf += chunk
        hold = 0
        max_hold = 24
        for size in range(1, min(max_hold, len(self._buf)) + 1):
            tail = self._buf[-size:]
            if any(marker.startswith(tail) for marker in _MARKERS):
                hold = size
        stable = self._buf[:-hold] if hold else self._buf
        self._buf = self._buf[-hold:] if hold else ""
        cut = _marker_index(stable)
        if cut is None:
            return stable
        self._drop = True
        self._buf = ""
        return stable[:cut]

    def flush(self) -> str:
        if self._drop:
            self._buf = ""
            return ""
        text = strip_leaked_tool_markup(self._buf)
        self._buf = ""
        return text
