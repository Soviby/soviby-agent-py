# AI小助手 Python 版

基于 Pydantic AI + FastAPI 的 AI 助手：模型流式对话，带原生零构建的 Web 客户端，支持自定义工具、技能（Skill）与 MCP 外部工具服务。工具的写法和 browser-use 一样：一个函数是一个工具，说明写在 `@tools.action` 里，参数说明写在 `Field` 上。

## 特性一览

- **流式对话**：SSE 事件流 `chat` → `token`… + `step`（思考过程：调用了哪个技能 / MCP / 工具）→ `done`，聊天窗口折叠面板实时展示
- **内置工具**：`query_ip_location`（IP 归属地）+ `query_weather`（实况与三天预报），问天气没说城市会先查 IP 再查天气
- **MCP 支持**：`data/mcp/servers.json` 配好服务（stdio / 流式 HTTP），重启自动连接并注册工具给模型；管理员面板可视化管理，格式与 Claude Desktop 一致
- **技能（Skill）**：参考 Anthropic Agent Skills 的渐进披露——`data/skills/` 放技能文件夹（`SKILL.md` 指令 + 可选 `references/` 细分文档），模型按任务自动读指令、写工作文件、执行技能脚本；示例技能 architecture-diagram（画 Excalidraw 架构图）放 `data/skills/` 使用
- **配置化**：助手名字、系统提示词、管理员名单、监听地址全在 `.env`
- **用户体系**：注册 / 登录 / 访客三种进入方式，管理员 / 普通用户 / 访客三种身份；管理员在网页端管理用户、开关注册与访客入口
- **响应式 Web**：同一地址桌面与手机共用，窄屏聊天列表收抽屉

## 快速开始

在这个目录里：

```bash
uv sync
cp .env.example .env
```

`.env` 里填 `DEEPSEEK_API_KEY` 和 `AUTH_SECRET`，然后启动：

```bash
uv run soviby-agent-py
```

浏览器打开 `http://127.0.0.1:3000`：注册或登录（密码至少 8 位，勾「记住这台设备」30 天内免登录），或点「访客进入」直接试用。直接说话新建聊天，左侧聊天列表点一下接上旧聊天。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/usage.md](docs/usage.md) | 客户端使用：登录方式、聊天操作、管理员设置、手机真机访问 |
| [docs/features.md](docs/features.md) | 功能与配置：工具系统、技能（Skill）、MCP、配置项、用户身份与管理、SSE 协议 |
| [docs/mcp.md](docs/mcp.md) | MCP：配置格式、管理面板、管理接口、演示服务器 |
| [docs/structure.md](docs/structure.md) | 目录地图与建议阅读顺序 |
