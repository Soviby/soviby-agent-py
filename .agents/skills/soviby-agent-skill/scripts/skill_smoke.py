#!/usr/bin/env python
"""技能接口冒烟 + SSE 触发断言（幂等：结束恢复启停状态）。

用法（仓库根执行，服务先起好）：
    uv run python .agents/skills/soviby-agent-skill/scripts/skill_smoke.py \
        --base http://127.0.0.1:3110 \
        --admin-email smoke-admin@gmail.com --admin-password smoke-admin-123 \
        [--member-email web-smoke@gmail.com --member-password web-smoke-123] \
        [--skill-name architecture-diagram] [--skip-sse] [--skip-interface] [--prompt 话术]

接口层 21 项：三级权限 / 列表字段 / 启停往返 / 正反路径 / reload。
SSE 层（需有效 DEEPSEEK_API_KEY）：技能话术真调一次模型，断言 done 到达、token 块>5、回答>300 字。
「模型真的调了 read_skill」以服务日志为准（SSE 客户端看不到工具调用），脚本结尾给出 grep 命令——
逐轮断言姿势见 references/testing.md §3。
"""

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8")  # 防控制台 GBK 乱码
except AttributeError:
    pass

PASS = 0
FAIL = 0


def ck(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f" —— {detail}" if detail else ""))


def api(base: str, token: str | None, path: str, method: str = "GET", body: dict | None = None):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"content-type": "application/json",
                 **({"authorization": f"Bearer {token}"} if token else {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {}


def login(base: str, email: str, password: str) -> str:
    data = urllib.parse.urlencode({"username": email, "password": password}).encode()
    req = urllib.request.Request(base + "/auth/jwt/login", data=data, method="POST")
    payload = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    return payload.get("access_token", "")


def sse(base: str, token: str, text: str, timeout: int = 160):
    body = json.dumps({"text": text}).encode()
    req = urllib.request.Request(
        base + "/messages", data=body, method="POST",
        headers={"authorization": f"Bearer {token}", "content-type": "application/json"},
    )
    events: list[str] = []
    tokens: list[str] = []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        cur = None
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if line.startswith("event:"):
                cur = line[6:].strip()
                events.append(cur)
            elif line.startswith("data:") and cur == "token":
                try:
                    tokens.append(json.loads(line[5:].strip()).get("text", ""))
                except ValueError:
                    pass
    return events, "".join(tokens)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3110")
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--admin-password", required=True)
    parser.add_argument("--member-email")
    parser.add_argument("--member-password")
    parser.add_argument("--skill-name", default="architecture-diagram")
    parser.add_argument("--prompt", default="阅读当前项目画架构图")
    parser.add_argument("--skip-interface", action="store_true")
    parser.add_argument("--skip-sse", action="store_true")
    args = parser.parse_args()

    base = args.base.rstrip("/")
    name = args.skill_name

    admin = login(base, args.admin_email, args.admin_password)
    ck("admin 登录", len(admin) > 50)

    if not args.skip_interface:
        member = ""
        if args.member_email and args.member_password:
            member = login(base, args.member_email, args.member_password)
            ck("member 登录", len(member) > 50)
            ck("无 token 401", api(base, None, "/admin/skills")[0] == 401)
            ck("member 403", api(base, member, "/admin/skills")[0] == 403)

        status, listed = api(base, admin, "/admin/skills")
        ck("admin 200", status == 200)
        skills = listed.get("skills", [])
        target = next((s for s in skills if s["name"] == name), None)
        ck("目标技能在列表", target is not None)
        if target:
            ck("builtin 字段存在", isinstance(target.get("builtin"), bool))
            ck("fileCount 合理", isinstance(target.get("fileCount"), int) and target["fileCount"] > 0)
            ck("无 error 或有文案", isinstance(target.get("error", ""), str))
            ck("skillsDir 非空", bool(listed.get("skillsDir")))

        # 启停往返（记录初始状态，结束恢复）
        orig = bool(target and target.get("enabled"))
        ck("停用 ok", api(base, admin, f"/admin/skills/{name}", "PATCH", {"enabled": False})[1].get("ok") is True)
        status, listed = api(base, admin, "/admin/skills")
        now = next((s for s in listed.get("skills", []) if s["name"] == name), {})
        ck("停用后 enabled=false", now.get("enabled") is False)
        ck("恢复 ok", api(base, admin, f"/admin/skills/{name}", "PATCH", {"enabled": orig})[1].get("ok") is True)

        ck("PATCH 空体 400", api(base, admin, f"/admin/skills/{name}", "PATCH", {})[0] == 400)
        ck("PATCH 不存在 404",
           api(base, admin, "/admin/skills/not-exist-cn", "PATCH", {"enabled": False})[0] == 404)
        ck("DELETE 不存在 404", api(base, admin, "/admin/skills/not-exist-cn", "DELETE")[0] == 404)
        status, reloaded = api(base, admin, "/admin/skills/reload", "POST", {})
        ck("reload 返回列表", status == 200 and any(s["name"] == name for s in reloaded.get("skills", [])))

    if not args.skip_sse:
        t0 = time.time()
        events, text = sse(base, admin, args.prompt)
        chunks = events.count("token")
        ck("SSE done 到达", events[-1:] == ["done"], str(events[-3:]))
        ck("SSE 回答完整（token>5 且 >300 字）", chunks > 5 and len(text) > 300,
           f"chunks={chunks} chars={len(text)}")
        print(f"      （话术耗时 {time.time() - t0:.0f}s，回答 {len(text)} 字）")
        print("      >>> 触发断言：在服务端日志执行 grep \"调用 tools --- read_skill\" 并与话术配对（testing.md §3）")

    print(f"\n冒烟结果：{PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
