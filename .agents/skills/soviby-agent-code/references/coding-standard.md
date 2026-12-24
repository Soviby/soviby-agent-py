# 代码规范细节：目录地图、接口事实与已知坑

什么时候看：排障时、写非工具类代码（路由 / 服务 / 库表 / 配置）前、或对接口形状拿不准时。工具怎么写看 SKILL.md 铁律即可，这里不重复。

## 目录地图

- `app/config.py`：pydantic-settings 配置（.env）。**list 字段必须 `Annotated[list[str], NoDecode]` + before validator 手拆逗号**——pydantic 默认把 env 值当 JSON 解析，非 JSON 直接 SettingsError
- `app/main.py`：创建应用、挂 `web/` 静态目录（API 路由先注册故优先匹配，不被静态目录挡）、启动；生命周期=`@asynccontextmanager` 的 lifespan 函数（FastAPI 文档标准写法，只编排子系统启停，MCP 细节在 app/mcp/lifespan.py）
- `app/routers/__init__.py`：全部路由注册；`routers/chats.py`：SSE 聊天
- `app/services/`：`users.py`（fastapi-users + JWT + 管理员判定）、`chats.py`（聊天读写，prepare/release 防并发）
- `app/agent_loop/`：`agent.py`（pydantic_ai 循环 + 流式，`agent.iter()` 逐节点流式——见坑「run_stream 截断」）、`llm.py`（DeepSeek 连接）、`prompt.py`（`get_system_prompt()` 组装：配置人设 + 技能清单每轮现取）

- `app/tools/`：工具包（registry / common / 一个工具一个文件），规范见 SKILL.md；`skills.py` 是技能工具（read_skill / read_skill_file / write_skill_file / run_skill_script，实现细则见 soviby-agent-skill 技能）

- `app/skills/`：技能系统（渐进披露：清单进系统提示、read_skill/read_skill_file/write_skill_file/run_skill_script 四工具——写与跑都限技能目录内，SKILL.md 与 references/scripts/assets 对模型只读）。`manager.py`（扫描 data/skills/*/SKILL.md、简易 frontmatter 解析、启停名单存 app_settings、内置示例 builtin/ 机制保留但当前为空、护栏 64 技能/16000/30000 截断/写入 20 万/脚本超时 120s 上限；示例技能脚本依赖 pillow）；添加技能、测试冒烟、部署验证全流程见 soviby-agent-skill 技能；技能目录=仓库根 data/skills/（gitignored，运行时数据）

- `app/logger.py`：全局日志（logging 标准库，模式参考 mini-sql-mcp）。入口 main() 调 setup_logging() 输出 stdout；模块内 `logging.getLogger(__name__)` 打日志，不再 print
- `app/mcp/`：MCP 客户端子系统（与 app/tools 的注册表并行，别混）。`manager.py` 连接生命周期（30 秒守护重连、process_tool_call 调用钩子）、`lifespan.py`（应用启停外壳：start 丢 asyncio 后台任务、stop 先杀启动任务再断开，异常处理精确两段式只吞 CancelledError/Exception；main.py 的 lifespan 函数只编排它）、`config.py`（data/mcp/servers.json 解析/打码）、`log.py`（环形日志 Handler，挂在 "app.mcp" logger 上）。工具集经 `manager.agent_toolsets()` 注入 agent.py 的 pydantic_ai Agent（PrefixedToolset 自动加「服务名_」前缀）；管理接口在 routers/admin.py 的 /admin/mcp*；配置目录=仓库根 data/mcp/（gitignored；运行时数据统一在 data/：SQLite=data/agent.sqlite 三件套、MCP 配置=data/mcp/servers.json）
- `app/db/`：`models.py`（SQLAlchemy 表）、`database.py`（连接与建表）
- `app/schemas/`：`dto.py` 请求体、`vo.py` 返回
- `web/`：原生 ES modules 前端，无构建。**全 LF 行尾**（app/ 内部行尾混排，见下方坑）

## 接口事实

- 消息：`POST /messages`（新聊天，body `{"text": ...}`）、`POST /chats/{id}/messages`（续聊）、`GET /chats/{id}/messages`（历史，同路径）、`GET /chats`（列表）
- 认证：`POST /auth/register`（JSON email/password，密码≥8 位）、`POST /auth/jwt/login`（**表单** username/password + 可选 `remember_me`，勾了签 30 天令牌、没勾 1 小时）、`POST /auth/guest`（访客免注册直接进，服务端限 1 个会话、5 次对话，限额在 services/chats.py）
- SSE 事件四样：`chat`（chatId）→ `token`（text 增量）×N → `done`（全文）/ `error`（message）；服务端 json.dumps 输出冒号带空格，正则提取 chatId 要算上空格
- fastapi-users 错误形状三种：`LOGIN_BAD_CREDENTIALS` / `REGISTER_USER_ALREADY_EXISTS` = detail 字符串、`PASSWORD_TOO_SHORT` = detail{code,reason}、邮箱非法 = 422 detail 数组
- DeepSeek：不接受 strict tool 也不接受 allowed_tools（llm.py 的 profile 已关）；thinking 已 disabled
- 管理员：邮箱在 ADMIN_EMAILS 名单（validator 已转小写）即 admin，接口挂 `current_admin` 依赖。用户管理与系统开关= `/admin/users`（GET 列表 / POST 添加）、`/admin/users/{id}`（PATCH 改名改密码 / DELETE 连带删名下聊天，不能删自己）、`/admin/settings`（GET/PUT 开放注册与访客开关，存 app_settings 表）；`/app/info` 额外下发 `registrationOpen` / `guestEnabled`，登录页按它隐藏注册页签和访客按钮；管理员增改账号走 services/accounts.py 直接写库（绕过邮箱可达性校验）
- MCP：stdio=StdioTransport、HTTP=MCPToolset(url)（fastmcp 4.2，协议版本 2025-11-25，首次 `server/discover` 请求回 -32601 是正常回退）；`/admin/mcp`（状态/env 打码）、`/admin/mcp/logs?since=`（增量日志）、`/admin/mcp/reload`、`/admin/mcp/servers` 增删改——全部挂 current_admin
- 技能：`GET /admin/skills`（列表：builtin/fileCount/sizeBytes/files/error）、`PATCH/DELETE /admin/skills/{name}`（启停/删除）、`POST /admin/skills/reload`（毫秒级重扫同步返回）——全部挂 current_admin
- 日志：统一 logging 标准库——app/logger.py 的 setup_logging()（stdout，格式「时间 级别 [logger名] 消息」）；MCP 环形缓冲挂在 "app.mcp" logger（/admin/mcp/logs 数据源），server 归属 `extra={"server": 名字}`；agent 循环 per-token delta 是 debug 级（INFO 下不刷屏）

## 已知坑（现象 → 对策）

- Open-Meteo 地理编码不认「广州市」这类全称（「深圳」反而认）→ `weather.py 的 _geocode` 已做「市」后缀去尾重试；新工具接地理库/名称库时注意同类「简称收录」问题
- ip-api.com 免费层只有 HTTP（HTTPS 要付费）且限 45 次/分钟 → 用 `http://`，不要顺手改成 https
- 用户表名是单数 `user`（fastapi-users 基类定的），不是 users——裸 SQL / inspect 补列用错表名会静默跳过（database.py 老库补列踩过：500 no such column: user.name 才暴露）
- Git Bash 的 `/tmp` 与 Windows python 不互通（python 读 `/tmp` 文件报 FileNotFoundError）→ 冒烟临时文件统一放 `C:/Users/Soviby/AppData/Local/Temp`
- 后台 Bash 任务里 python stdout 是块缓冲，日志里工具调用行刷得晚 → 断言以 SSE done 事件内容为准，服务端日志只作旁证
- Read/Grep 对 `web/js` 里 Authorization 头行显示 [redacted] 是展示层脱敏，文件本身没坏 → 改这些行前用别行做锚点
- `uv run python -m compileall` 只查语法不查 import → 导入/接线错误要靠 `python -c` 实际 import 或冒烟暴露，compileall 绿 ≠ 能跑
- 本会话 PATH 可能没有 uv → 用绝对路径 `C:/Users/Soviby/.local/bin/uv.exe`
- Windows 下 stdio 型 MCP 的 python 子进程接管道默认 GBK 编码，输出中文会让官方 SDK 按 UTF-8 解码炸掉读循环（initialize 纯 ASCII 能过、tools/list 带中文必挂）→ manager 已默认给子进程注入 `PYTHONUTF8=1`；自写 MCP 服务器请显式 `sys.stdout.buffer.write(...encode("utf-8"))`
- 仓库行尾混排：app/ 老文件（main/routers/services/agent_loop 等）是 CRLF，app/mcp/、app/skills/、docs/ 与 README.md 是 LF（2026-12-22 README 拆分起 README 转 LF） → 批量改动用 python `open(..., newline="")` 读写保行尾，多行锚点先探测目标文件行尾；Edit 工具在 CRLF 文件上多行锚点会报行尾不匹配
- 本机 Git Bash 的 `grep -q $'\r'` 对 CRLF 检测不可靠（全部误报 LF）→ 行尾判定用 python 字节统计（`data.count(b'\r\n')`）或信 Edit 报错；Edit 对 CRLF 文件可能报锚点未命中但内容实际已部分落盘 → CRLF 文件一律 python 字节级替换，改完立即 compileall + 全链 import
- pydantic-ai 2.68 的 `run_stream` 把「第一段文本」当最终输出并停止图（模型先说一句再调工具时回复只剩那一句）→ agent.py 已改 `agent.iter()` 逐节点流式（`node.stream(run.ctx)`）；改动流式实现必须用「阅读当前项目画架构图」话术回归，详见 soviby-agent-skill 技能 pitfalls.md
- 前端设置弹窗的 grid/flex 链条上，nowrap 文本（路径/命令）的 min-content 会把容器顶出屏幕 → 相关 grid 已显式 `grid-template-columns: minmax(0, 1fr)`（settings-modal / mcp-server-list / mcp-row），新增长文本区块记得照做
- Starlette lifespan 有两种官方形态：`@asynccontextmanager` 异步上下文函数（FastAPI 文档标准写法，本仓库采用）与协议对象（类实例带 __aenter__/__aexit__，本仓库试过一版后还原，只保留教训）。若将来用协议对象记得三件事：starlette 对非函数 lifespan 原样存用、服务期以 `lifespan_context(app)` 调用（传类让 starlette 实例化，或让实例可调用）、`__aenter__` 返回值必须 None——非 None 会被当 lifespan state，scope 不支持直接 RuntimeError
