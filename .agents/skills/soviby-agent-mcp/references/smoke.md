# 四层冒烟：直测 → 接口 → SSE 端到端 → 浏览器

**什么时候看**：接入新 MCP 服务后、或改了 app/mcp 服务端代码后做验证时。按顺序做，上一层不过不进下一层。

前置：`PORT=3110 ADMIN_EMAILS=<管理员邮箱> uv run soviby-agent-py` 起服务（环境变量临时覆盖，不动 .env）。开发库测试账号：管理员 `smoke-admin@gmail.com` / `smoke-admin-123`，普通用户 `web-smoke@gmail.com` / `web-smoke-123`（均为冒烟遗留测试账号；NAS 上用 .env 的 ADMIN_EMAILS 名单账号）。

## 1. 直测（应用外证明协议通）

手喂管道（stdio）：

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | python -u <服务器脚本>
```

应看到 id=1、id=2 两行 result。若 initialize 过了而 tools/list 没回，先查中文编码（见 pitfalls.md）。HTTP 型先 `curl -X POST <url> -H "content-type: application/json" -d '{"jsonrpc":"2.0","id":1,"method":"ping"}'` 验活。

## 2. 接口冒烟（幂等脚本，约 16 项）

```bash
# 基础路径（不要求有已连接服务）
python .agents/skills/soviby-agent-mcp/scripts/mcp_smoke.py \
  --base http://127.0.0.1:3110 \
  --admin-email smoke-admin@gmail.com --admin-password smoke-admin-123 \
  --member-email web-smoke@gmail.com --member-password web-smoke-123

# 完整路径（加测「添加即自动连接」）：先起演示服务器
python data/mcp/examples/http_echo.py &
python .agents/skills/soviby-agent-mcp/scripts/mcp_smoke.py ... --positive-url http://127.0.0.1:9876/mcp
```

覆盖：401/403/200 三级权限、configPath、日志增量游标、非法名/缺字段/重名 400、临时服务加删（自清理，enabled=false 不依赖外部服务）、启停 PATCH、404、reload。服务端有已连服务时额外断言状态与 toolCount。

## 3. SSE 端到端（模型真调一次）

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:3110/auth/jwt/login -d "username=<管理员>" -d "password=<密码>" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -s -N -X POST http://127.0.0.1:3110/messages -H "content-type: application/json" \
  -H "authorization: Bearer $TOKEN" \
  -d '{"text":"请调用 <前缀_工具名> 工具，参数 text 填 MCP冒烟测试，把工具返回的原话告诉我"}'
```

PASS 判据：`done` 事件文本包含工具返回值（如 `pong: MCP冒烟测试`），且 `/admin/mcp/logs` 出现「调用工具 …/工具 … 完成」两条。注意 curl 的 `-d "a=b&c=d"` 要整体加引号且用分开的 `-d` 传多字段。

## 4. 浏览器

登录管理员 → 设置：MCP 分页看状态卡（类型/状态/工具芯片/「查看工具」展开的工具名+描述/命令行或地址）、添加表单类型切换、停用/启用、删除（确认框）；日志分页看实时日志随上面第 3 步滚动出现调用行（日志已独立分页，与 MCP 分页共用轮询）；切分页时弹窗顶边不动只向下伸缩；400px 窄屏弹窗不应横向溢出。

## 幂等与遗留

冒烟脚本自清理临时服务；SSE 端到端会在库里留下一条冒烟聊天（属正常遗留，与其它批次一致）。改了 app/ 代码才需要走 soviby-agent-deploy 重建镜像；只加服务/改配置用面板「重新加载」即可。
