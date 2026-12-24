# 接入一个 MCP 服务

**什么时候看**：要把一个 MCP 服务接进本项目前——手编配置、走 UI 添加、或自己开发独立 MCP 服务器时。

## 配置文件字段（data/mcp/servers.json）

顶层固定 `{"mcpServers": {名字: 条目}}`，与 Claude Desktop / Cherry Studio 通用。名字 1~61 字，中英文/数字/点/横线/下划线/空格；给模型的工具名前缀由名字清洗而来（非 `[A-Za-z0-9_-]` 字符换 `_`，清空回退 mcp1/mcp2，撞车加序号）。

| 字段 | 适用 | 说明 |
|---|---|---|
| `command` | stdio | 必填，可执行命令（要在 PATH 里） |
| `args` | stdio | 字符串数组 |
| `env` | stdio | 对象；叠加在系统变量白名单（PATH/HOME 等）之上，**应用 .env 不外泄**；`PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8` 已默认注入，可覆盖 |
| `cwd` | stdio | 工作目录，相对启动目录 |
| `url` | http | 必填，`http(s)://` 开头，**完整端点路径**（官方 SDK 服务默认 `/mcp`；只写服务根地址会报 MCPError: Not Found） |
| `headers` | http | 对象，随请求头发送（常放鉴权） |
| `enabled` | 通用 | 默认 true；false=只留配置不连接 |
| `timeout` | 通用 | 连接初始化超时秒数，默认 15，慢启动的 npx 服务调大 |
| `note` | 通用 | 备注，显示在面板卡片上 |

stdio 与 http 有其一即可（都有按 stdio 处理）；UI 编辑不换传输类型，要换就删了重加。

## UI 添加（推荐日常用）

管理员「设置 → MCP → ＋添加服务」：类型选「标准输入输出」填命令/参数（每行一个）/环境变量（每行 `KEY=VALUE`）；选「流式 HTTP」填地址/请求头（每行 `KEY: VALUE`）。「添加后立即连接」勾上则保存即连。管理接口返回里 env/headers 的值打码成 `******`，编辑提交时自动用旧值还原。

## 自写独立 MCP 服务器（最小协议要点）

传输二选一：stdio=stdin/stdout 逐行 JSON-RPC 2.0；流式 HTTP=POST 一个端点回 JSON-RPC（通知回 202 空包）。必须实现：

1. `initialize` → 回 `{"protocolVersion": <客户端请求的版本>, "capabilities": {"tools": {}}, "serverInfo": {...}}`。
2. `notifications/initialized` 等无 id 消息：不回包。
3. `tools/list` → `{"tools": [{"name", "description", "inputSchema"(JSON Schema)}]}`。
4. `tools/call` → `{"content": [{"type": "text", "text": "..."}], "isError": false}`；失败 `isError: true`（客户端会把错误还给模型重试）。
5. 未知方法（含 fastmcp 先发的 `server/discover`）回 `{"error": {"code": -32601, ...}}`——客户端按「不支持」回退，属正常。

红线：stdout 只许写协议 JSON（调试信息走 logging 落文件，见下方日志模式）；**编码显式 UTF-8**——python 写法 `sys.stdout.buffer.write((json+"\n").encode("utf-8"))`，别依赖默认编码。

参考实现与日志模式（开发新 MCP 服务器照这个仓库）：课件包 `code/mini-sql-mcp/`（`E:\workspace\tutorhub\content\aiagent-advanced-course\code\mini-sql-mcp`）。其 `server/logger.py` 是日志惯例模板：`setup_logging()` 用标准 logging 把日志落 `log.txt`（UTF-8、stdout 留给协议），各模块 `logging.getLogger("名字")` 打 info/warning——日志一律走 logging，不 print。

已部署形态（2026-12-22，NAS）：mini-sql-mcp 以容器常驻——镜像 `mini-sql-mcp:latest`（子仓 `deploy-docker` 分支 `server/Dockerfile`，构建目录 NAS `/volume1/docker/mini-sql-mcp/build`，依赖 uv export 生成 requirements 后钉 PyPI IP 构建），容器名 `mini-sql-mcp`，端口 **3111→8000**，与 soviby-agent-py 同在 docker 网络 `soviby-mcp`（容器名即 DNS，servers.json 的 url 写 `http://mini-sql-mcp:8000/mcp`）。demo.sqlite 只读随镜像分发，`SELECT COUNT(*) FROM characters` = 1 可作冒烟断言。SDK v2 `mcp.run("streamable-http")` 默认端点即 `/mcp`，initialize 会发 `mcp-session-id` 头（手测 curl 回传时要 `tr -d '\r'`）。

零依赖模板：`data/mcp/examples/stdio_echo.py`（stdio）、`data/mcp/examples/http_echo.py`（流式 HTTP，起在 9876 端口）。servers.json 里预置了对应的停用演示条目，把 `enabled` 改 true（或在面板点「启用」）即可试。

## 工具设计约束（模型端上限）

工具名（含前缀）超 64 字符会被跳过并写警告日志；描述超 1024 字符自动截断。inputSchema 就是标准 JSON Schema，模型的 function calling 直接用它。
