"""MCP 配置文件：servers.json，位置固定在 data/ 目录（data/mcp/，与 data/agent.sqlite 同级；NAS 上随 data 目录挂载持久化）。

格式与 Claude Desktop / Cherry Studio 等主流客户端一致（mcpServers 键），可以直接把
别人分享的 MCP 配置抄进来：

{
  "mcpServers": {
    "echo":   {"command": "python", "args": ["-u", "server.py"], "env": {"KEY": "v"}},
    "remote": {"url": "http://127.0.0.1:9876/mcp", "headers": {"Authorization": "Bearer xx"}},
    "备用":    {"url": "...", "enabled": false, "note": "暂时停用"}
  }
}

stdio 型必填 command（args/env/cwd 可选），流式 HTTP 型必填 url（headers 可选）；
每项通用可选字段：enabled（默认 true）、timeout（连接初始化超时秒数，默认 15）、note。
本文件在 .gitignore 里（可能带密钥），不入库。
"""

import json
import os
import re
from pathlib import Path
from typing import Any

# 显示名：中英文、数字、点、横线、下划线、空格都行，不许路径分隔符和引号这类字符
NAME_RE = re.compile(r"^[\w][\w .\-]{0,60}$", re.UNICODE)
# 工具名前缀给模型看，只能 ASCII（DeepSeek 的 function name 要求），不安全的字符换成 _
_PREFIX_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
MAX_TIMEOUT = 600
SECRET_MASK = "******"


def config_dir() -> Path:
    # 和 agent.sqlite 放一起（都在 data/）：本地开发=仓库根/data/mcp；容器里 DB_PATH=/app/data/agent.sqlite → /app/data/mcp
    from app.db.database import DB_PATH

    return DB_PATH.parent / "mcp"


def config_path() -> Path:
    return config_dir() / "servers.json"


def valid_name(name: object) -> bool:
    return isinstance(name, str) and bool(NAME_RE.match(name))


def sanitize_prefix(name: str, used: set[str]) -> str:
    """服务名 → 工具名前缀（ASCII）。清完为空就回退 mcp1/mcp2…，撞车加序号。"""
    prefix = _PREFIX_UNSAFE.sub("_", name).strip("_")[:20]
    candidate = prefix or ""
    index = 1
    while candidate == "" or candidate in used:
        candidate = f"{prefix or 'mcp'}{index}"
        index += 1
    return candidate


def entry_transport(raw: dict[str, Any]) -> str | None:
    if "command" in raw:
        return "stdio"
    if "url" in raw:
        return "http"
    return None


def _str_dict(value: object) -> dict[str, str] | None:
    if value is None:
        return {}
    if not isinstance(value, dict):
        return None
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            return None
        result[key] = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
    return result


def parse_entry(raw: object) -> tuple[dict[str, Any] | None, str | None]:
    """校验单个服务配置，返回（规整后的条目, 错误文案）。未知键原样保留，别把用户注释洗掉。"""
    if not isinstance(raw, dict) or not raw:
        return None, "配置必须是一个对象"
    transport = entry_transport(raw)
    if transport is None:
        return None, "stdio 型要有 command，流式 HTTP 型要有 url，两者必须有其一"
    entry = dict(raw)  # 浅拷贝保留未知键
    entry["_transport"] = transport
    if transport == "stdio":
        if not isinstance(raw["command"], str) or not raw["command"].strip():
            return None, "command 必须是非空字符串"
        args = raw.get("args")
        if args is not None:
            if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
                return None, "args 必须是字符串数组"
        env = _str_dict(raw.get("env"))
        if env is None:
            return None, "env 必须是字符串到字符串的对象"
        entry["env"] = env
        cwd = raw.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or not cwd.strip()):
            return None, "cwd 必须是非空字符串"
    else:
        if not isinstance(raw["url"], str) or not raw["url"].strip().startswith(("http://", "https://")):
            return None, "url 必须是 http(s):// 开头的地址"
        headers = _str_dict(raw.get("headers"))
        if headers is None:
            return None, "headers 必须是字符串到字符串的对象"
        entry["headers"] = headers
    timeout = raw.get("timeout")
    if timeout is not None:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not (1 <= timeout <= MAX_TIMEOUT):
            return None, f"timeout 必须是 1~{MAX_TIMEOUT} 的秒数"
    enabled = raw.get("enabled")
    if enabled is not None and not isinstance(enabled, bool):
        return None, "enabled 必须是 true/false"
    note = raw.get("note")
    if note is not None and not isinstance(note, str):
        return None, "note 必须是字符串"
    return entry, None


def entry_from_input(*, command: str | None, url: str | None, args: list[str] | None, env: dict[str, str] | None,
                     headers: dict[str, str] | None, cwd: str | None, timeout: float | None,
                     enabled: bool | None, note: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """管理员面板/接口来的字段 → 配置条目。command/url 都没填时报错。"""
    raw: dict[str, Any] = {}
    if command:
        raw["command"] = command.strip()
        if args:
            raw["args"] = [item for item in args if item != ""]
        if env:
            raw["env"] = env
        if cwd:
            raw["cwd"] = cwd.strip()
    elif url:
        raw["url"] = url.strip()
        if headers:
            raw["headers"] = headers
    else:
        return None, "stdio 型要填 command（命令），流式 HTTP 型要填 url（地址），两者必须填一个"
    if timeout is not None:
        raw["timeout"] = timeout
    if enabled is not None:
        raw["enabled"] = enabled
    if note:
        raw["note"] = note.strip()[:100]
    return parse_entry(raw)


def entry_enabled(entry: dict[str, Any]) -> bool:
    return entry.get("enabled") is not False


def load_entries() -> tuple[dict[str, dict[str, Any]], list[str]]:
    """读配置文件。文件不存在=空配置（不算问题）；单个条目坏掉不影响别的条目。"""
    path = config_path()
    if not path.exists():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {}, [f"配置文件读不出来（{path}）：{error}"]
    if not isinstance(data, dict):
        return {}, [f"配置文件格式不对（{path}）：顶层要是一个 JSON 对象"]
    servers = data.get("mcpServers")
    if servers is None:
        # 兼容把条目直接写在顶层的写法（fastmcp 也认这种）
        servers = {key: value for key, value in data.items() if isinstance(value, dict)}
    if not isinstance(servers, dict):
        return {}, ["mcpServers 必须是一个对象"]
    entries: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for name, raw in servers.items():
        if not valid_name(name):
            problems.append(f"服务名不合法：{name!r}（中英文/数字/点/横线/下划线/空格，1~61 字）")
            continue
        entry, error = parse_entry(raw)
        if error is not None:
            problems.append(f"服务 {name} 配置有问题：{error}")
            continue
        entries[name] = entry
    return entries, problems


def save_entries(entries: dict[str, dict[str, Any]]) -> None:
    """原子写回配置文件（临时文件 + 替换），保证目录存在。"""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"mcpServers": {name: _public_entry(entry) for name, entry in entries.items()}}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _public_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """写回文件时去掉内部字段（_transport）。"""
    return {key: value for key, value in entry.items() if not key.startswith("_")}


def mask_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """给管理接口看的条目：env/headers 的值打码，密钥不回传浏览器。"""
    masked = _public_entry(entry)
    for key in ("env", "headers"):
        value = masked.get(key)
        if isinstance(value, dict):
            masked[key] = {k: (SECRET_MASK if v else "") for k, v in value.items()}
    return masked


def unmask_entry(new: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    """编辑提交时打码值（******）用旧配置里的真实值替换。"""
    for key in ("env", "headers"):
        if not isinstance(new.get(key), dict):
            continue
        fixed = dict(new[key])
        if isinstance(old.get(key), dict):
            for name, value in fixed.items():
                if value == SECRET_MASK and name in old[key]:
                    fixed[name] = old[key][name]
        new[key] = fixed
    return new
