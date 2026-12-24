# 目录地图与阅读顺序

「什么时候看」：要找某块功能在哪个文件、或第一次读代码不知道从哪下手时。

## 目录

- `app/config.py`：`.env` 里的配置。密钥、助手名字、系统提示词、管理员名单、监听地址
- `app/main.py`：创建应用、托管 web/ 静态目录并启动服务
- `app/routers/`：全部路由挂在这里（`__init__.py` 注册公开路由，`admin.py` 管理接口，`chats.py` 聊天接口）
- `app/services/users.py`：用户管理、JWT 和管理员判定
- `app/services/chats.py`：聊天记录的读写（含访客限额）
- `app/services/accounts.py`：管理员增删改用户、访客账号创建（直接写库，绕过注册校验）
- `app/services/appsettings.py`：运行时开关（开放注册 / 允许访客），存 `app_settings` 表
- `app/agent_loop/`：一次提问怎么跑，里面是模型和提示词
- `app/tools/`：全部工具。`registry.py` 是注册表（`@tools.action` 往里注册），`common.py` 是复用的请求代码，一个工具一个文件；`skills.py` 是技能工具（read_skill / read_skill_file / write_skill_file / run_skill_script）
- `app/skills/`：技能支持。`manager.py` 扫描 `data/skills/`（解析 SKILL.md frontmatter、启停名单、给系统提示供清单、给工具供读写跑），`builtin/` 是内置示例目录（当前为空，首启落地机制保留）
- `app/mcp/`：MCP 支持。`manager.py` 连接管理（启动发现工具、失败自动重连），`lifespan.py` 应用启停外壳（启动丢后台不阻塞端口监听、关停先杀启动任务再断开），`config.py` 读 `data/mcp/servers.json`，`log.py` 实时日志缓冲（挂 `app.mcp` logger，`app.skills` 的日志同进这份缓冲）；配置目录 `data/mcp/`（gitignored，可能带密钥）
- `app/logger.py`：全项目统一日志（logging 标准库）
- `app/schemas/`：接口的形状。`dto.py` 是请求体，`vo.py` 是返回给客户端的内容
- `app/db/models.py`：表，含用户、聊天和系统开关
- `app/db/database.py`：连接、建表与老库自动补列
- `data/`：运行时数据（SQLite 库、MCP 配置 `mcp/`、技能目录 `skills/`），整目录 gitignore 永不入库
- `web/`：Web 客户端。`index.html` 入口，`css/app.css` 响应式样式，`js/api.js` 接口封装，`js/sse.js` 流式响应解析，`js/state.js` 登录态，`js/ui.js` 视图与交互
- `.agents/skills/`：仓库内 Agent 技能（代码规范 / 部署 / MCP 接入的工作流沉淀）

## 建议阅读顺序

1. `app/main.py`
2. `app/agent_loop/agent.py`
3. `app/tools/`（注册表和全部工具）
4. `app/agent_loop/llm.py`
5. `app/db/models.py`
6. `app/db/database.py`
