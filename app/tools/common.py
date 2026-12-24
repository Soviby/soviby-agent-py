"""工具间复用的通用代码。工具模块都从这里拿，别复制粘贴。"""

import json
import urllib.request
from typing import Any

_TIMEOUT = 10  # 单次 HTTP 请求超时（秒）
_UA = "soviby-agent-py/0.1"  # 部分公共接口要求带 User-Agent

def http_get_json(url: str) -> Any:
    """GET 一个 JSON 接口并解析。超时或网络错误会抛异常，由调用方兜成错误文案。"""
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))

def error_text(exc: Exception) -> str:
    """把异常压成一行可读文案（给模型看）。"""
    return f"{exc.__class__.__name__}: {exc}"
