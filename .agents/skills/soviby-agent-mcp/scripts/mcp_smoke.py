# -*- coding: utf-8 -*-
"""MCP 管理接口幂等冒烟脚本（对运行中的 soviby-agent-py 服务）。

用法：
  python scripts/mcp_smoke.py --base http://127.0.0.1:3110 \
      --admin-email <管理员邮箱> --admin-password <密码> \
      [--member-email <普通用户> --member-password <密码>] \
      [--positive-url http://127.0.0.1:9876/mcp]

--positive-url 提供时额外测「添加即自动连接」正路径（需该地址的服务真的在跑，
如 data/mcp/examples/http_echo.py）。基础路径不依赖任何已连接服务；脚本自建自删临时
服务（mcp-smoke-temp），跑完服务列表恢复原状。
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TEMP_NAME = "mcp-smoke-temp"
results = []


def req(base, method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method)
    if body is not None:
        r.add_header("content-type", "application/json")
    if token:
        r.add_header("authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (("  | " + str(detail)[:180]) if detail and not ok else ""))


def token_of(base, email, password):
    data = urllib.parse.urlencode({"username": email, "password": password}).encode()
    r = urllib.request.Request(base + "/auth/jwt/login", data=data, method="POST")
    with urllib.request.urlopen(r, timeout=20) as resp:
        payload = json.loads(resp.read().decode())
    token = payload.get("access_token")
    if not token:
        raise SystemExit(f"登录失败：{email}")
    return token


def status_map(base, admin):
    _, data = req(base, "GET", "/admin/mcp", admin)
    return {item["name"]: item for item in data.get("servers", [])}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3110")
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--admin-password", required=True)
    parser.add_argument("--member-email")
    parser.add_argument("--member-password")
    parser.add_argument("--positive-url")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    # ---- 三级权限 ----
    s, _ = req(base, "GET", "/admin/mcp")
    check("无令牌 401", s == 401, s)
    if args.member_email:
        member = token_of(base, args.member_email, args.member_password)
        s, _ = req(base, "GET", "/admin/mcp", member)
        check("普通用户 403", s == 403, s)
    admin = token_of(base, args.admin_email, args.admin_password)
    s, data = req(base, "GET", "/admin/mcp", admin)
    check("管理员 200", s == 200, s)
    check("configPath 指向 mcp/servers.json",
          data.get("configPath", "").replace("\\", "/").endswith("mcp/servers.json"), data.get("configPath"))

    servers = {item["name"]: item for item in data.get("servers", [])}
    connected = [n for n, item in servers.items() if item["status"] == "connected"]
    if servers:
        check(f"已连接服务 {len(connected)} 个均有工具清单",
              all(servers[n].get("toolCount", 0) == len(servers[n].get("tools", [])) for n in connected))

    # ---- 实时日志 ----
    s, logs = req(base, "GET", "/admin/mcp/logs?since=0", admin)
    text = json.dumps(logs, ensure_ascii=False)
    check("日志接口结构 OK", s == 200 and "lines" in logs and "next" in logs, text[:120])
    if connected:
        check("日志含工具注册", "工具注册" in text, text[:200])
    _, logs2 = req(base, "GET", "/admin/mcp/logs?since={}".format(logs.get("next", 0)), admin)
    check("增量游标后无新增（结构）", isinstance(logs2.get("lines"), list), logs2)

    # ---- 添加：正反路径 ----
    s, d = req(base, "POST", "/admin/mcp/servers", admin, {"name": "bad name!", "command": "x"})
    check("非法服务名 400", s == 400, d)
    s, d = req(base, "POST", "/admin/mcp/servers", admin, {"name": "nourl"})
    check("缺 command/url 400", s == 400, d)
    if servers:
        any_name = next(iter(servers))
        s, d = req(base, "POST", "/admin/mcp/servers", admin, {"name": any_name, "command": "x"})
        check(f"重名 400（{any_name}）", s == 400, d)

    req(base, "DELETE", f"/admin/mcp/servers/{TEMP_NAME}", admin)  # 幂等：先清残留
    s, d = req(base, "POST", "/admin/mcp/servers", admin,
               {"name": TEMP_NAME, "url": args.positive_url or "http://127.0.0.1:9/mcp",
                "enabled": bool(args.positive_url), "note": "冒烟临时服务"})
    check("添加临时服务 200", s == 200, d)

    if args.positive_url:
        ok = False
        last = None
        for _ in range(15):
            time.sleep(1)
            last = status_map(base, admin).get(TEMP_NAME, {})
            if last.get("status") == "connected":
                ok = True
                break
        check("正路径：临时服务自动连接成功", ok, last)
        _, logs3 = req(base, "GET", "/admin/mcp/logs?since=0", admin)
        check("正路径：日志出现工具注册", "工具注册" in json.dumps(logs3, ensure_ascii=False))

    # ---- 启停 ----
    s, d = req(base, "PATCH", f"/admin/mcp/servers/{TEMP_NAME}", admin, {"enabled": False})
    check("停用 200", s == 200, d)
    time.sleep(1)
    item = status_map(base, admin).get(TEMP_NAME, {})
    check("停用后状态=disabled", item.get("status") == "disabled" and item.get("enabled") is False, item)
    s, d = req(base, "PATCH", f"/admin/mcp/servers/{TEMP_NAME}", admin, {"enabled": True})
    check("重新启用 200", s == 200, d)
    time.sleep(2)
    s, d = req(base, "PATCH", "/admin/mcp/servers/not-exist", admin, {"note": "x"})
    check("改不存在 404", s == 404, d)

    # ---- 删除 ----
    s, d = req(base, "DELETE", f"/admin/mcp/servers/{TEMP_NAME}", admin)
    check("删除 200", s == 200, d)
    s, d = req(base, "DELETE", f"/admin/mcp/servers/{TEMP_NAME}", admin)
    check("删不存在 404", s == 404, d)
    check("列表已无临时服务", TEMP_NAME not in status_map(base, admin))

    # ---- 重载 ----
    s, d = req(base, "POST", "/admin/mcp/reload", admin)
    check("重载 200", s == 200, d)

    passed = sum(1 for ok in results if ok)
    print(f"\n共 {len(results)} 项，通过 {passed} 项")
    if passed != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
