# MCP 支持（Model Context Protocol）

「什么时候看」：要给助手接外部工具（文件系统、数据库、浏览器、自家 API……）、排查 MCP 服务连不上、或想手编/迁移 MCP 配置时。

## 它是什么

MCP 是 Anthropic 推的开放协议：外部工具服务（MCP server）把工具暴露出来，智能体连接后自动发现并调用。本项目内置客户端（pydantic-ai + fastmcp，无新增依赖）：

- **每次重启自动执行**：读 `data/mcp/servers.json` → 逐个连接 → `tools/list` 发现全部工具 → 逐个写「工具注册」日志 → 注入每轮对话的 Agent。
- 连接失败**不影响应用启动**：记一条错误日志，后台每 30 秒自动重连；已连接的服务注入对话，失败的自动排除。
- 工具名自动加「服务名_」前缀防撞车（如 `echoio_ping`）；超长工具名（>64 字符）跳过、超长描述截断，坏配置不炸对话。

## 配置文件：`data/mcp/servers.json`

位置固定在 **`data/` 目录下的 `mcp/` 文件夹**，与 `data/agent.sqlite` 同级（本地开发=仓库根 `data/mcp/`；容器=/app/data/mcp，NAS 上整个 `data/` 目录挂载持久化）。格式与 Claude Desktop / Cherry Studio 通用：

```json
{
  "mcpServers": {
    "本地脚本": {
      "command": "python",
      "args": ["-u", "server.py"],
      "env": {"API_KEY": "xxx"},
      "cwd": "可选，工作目录"
    },
    "远程服务": {
      "url": "http://192.0.2.10:8000/mcp",
      "headers": {"Authorization": "Bearer xxx"}
    },
    "已停用的": { "url": "...", "enabled": false, "note": "备注显示在面板里" }
  }
}
```

- stdio 型必填 `command`（`args`/`env`/`cwd` 可选）；HTTP 型必填 `url`（`headers` 可选），两者有其一即可。
- 通用可选：`enabled`（默认 true）、`timeout`（连接初始化超时秒数，默认 15，慢启动的 npx 服务可调大）、`note`。
- 本文件在 `.gitignore` 里（env/headers 常带密钥），永不入库；手编保存后点面板里的「重新加载」生效。

## 管理面板（管理员 → 设置 → MCP）

- **服务卡片**：名称、类型（stdio / 流式 HTTP）、状态（已连接/连接中/失败/已停用）、工具数、工具清单、命令行或地址、失败原因；「查看工具」展开该服务完整工具列表（工具名 + 描述，即模型实际拿到的清单）。
- **添加服务**：表单选类型——stdio 填命令/参数（每行一个）/环境变量（每行 `KEY=VALUE`），流式 HTTP 填地址/请求头（每行 `KEY: VALUE`）。
- **实时日志**（设置 → 日志分页）：配置加载、连接、每个工具注册、每次调用（参数、耗时、成败）、服务端发来的日志消息，1.5 秒轮询刷新，打开 MCP/日志任一分页就开始收。
- **启停/删除/重新加载**：停用不断文件只断连接；删除会同步改 `servers.json`；「重新加载」= 断开全部 → 重读配置 → 重连。

## 接口（全部管理员权限，非管理员 403）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/admin/mcp` | 全部服务状态（env/headers 值打码成 `******`） |
| GET | `/admin/mcp/logs?since=序号` | 增量日志（实时日志的数据源） |
| POST | `/admin/mcp/reload` | 后台重载全部服务 |
| POST | `/admin/mcp/servers` | 添加服务并自动连接 |
| PATCH | `/admin/mcp/servers/{name}` | 改配置/启停（`******` 自动还原成旧值） |
| DELETE | `/admin/mcp/servers/{name}` | 删除服务 |

## 演示与安全边界

- `data/mcp/examples/stdio_echo.py`、`data/mcp/examples/http_echo.py`：两个零依赖的演示服务器（协议最小实现，可当模板）。`servers.json` 里预置了停用的演示条目，启用即可试。
- stdio 子进程只继承系统级环境变量（PATH、HOME 等）+ 配置里的 `env`，**应用的 `.env` 密钥不会泄给 MCP 服务**；另外默认注入 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`——Windows 下 python 子进程接管道默认 GBK，输出中文会把客户端解码炸掉（实测踩过）。

## 代码结构

`app/mcp/`：`log.py`（环形日志缓冲，挂在 `app.mcp` logger 上）、`config.py`（解析/校验/打码）、`manager.py`（连接生命周期、守护重连、调用钩子）；全项目日志统一走 `app/logger.py`（logging 标准库，参考 mini-sql-mcp 的模式）。Agent 在 `app/agent_loop/agent.py` 里带 `toolsets=mcp_manager.agent_toolsets()`；启动/停止挂在 `app/main.py` 的 lifespan；管理接口在 `app/routers/admin.py`。

## NAS 部署注意

运行时数据统一在 `data/`（容器内 `/app/data`：`agent.sqlite` 三件套 + `mcp/`），**重建容器时挂整个 data 目录**（`-v /volume1/docker/soviby-agent-py/data:/app/data`），数据库、MCP 配置与演示脚本一起持久化，不再单挂 mcp 目录。stdio 型服务还需要容器里有对应的运行时（python3 镜像自带；node/npx 类要看基础镜像）。
