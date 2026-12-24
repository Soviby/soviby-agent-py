# 功能与配置详解

「什么时候看」：要改助手人设 / 名字 / 管理员名单、加内置工具、弄清身份体系或 SSE 协议细节时。

## 工具系统

工具的写法和 browser-use 一样：一个函数一个工具，说明写在 `@tools.action` 里，参数说明写在 `Field` 上；模型和循环用 Pydantic AI。工具只放 `app/tools/`，一个工具一个文件，注册表在 `registry.py`，复用代码进 `common.py`。

内置工具（标准库实现，零新增依赖）：

- `query_ip_location`：IP 归属地（ip-api.com），不传 IP = 查本机出口
- `query_weather`：天气实况 + 三天预报（Open-Meteo）
- `list_project_files`：列本仓库某目录下的文件与子目录（单层、带大小），读源码前探路用
- `read_project_file`：读本仓库源码文件（文本后缀白名单、单次 3 万字符、可按行分段；`.env`、数据库、`data/`、`.git/` 等敏感与运行时路径一律拒绝）

工具描述里写了「问天气没说城市先调 query_ip_location」，真实对话里模型会自动串联两个工具。工具统一返回字符串、出错返回可读文案不抛异常（异常会打断流式响应）。加新工具的固定流程见仓库技能 `.agents/skills/soviby-agent-code/`。

## MCP

支持 MCP（Model Context Protocol）：`data/mcp/servers.json` 里配好服务（运行时数据目录 `data/` 下，与 `data/agent.sqlite` 同级），每次重启自动连接全部服务、发现所有工具并注册给模型，支持 stdio（本地命令）和流式 HTTP 两种。管理员「设置 → MCP」里能看状态、添加 / 停用 / 删除服务、实时看连接和调用的日志。

配置格式与 Claude Desktop 一致（`mcpServers`），完整说明（配置字段、管理面板、管理接口、演示服务器）见 [mcp.md](mcp.md)。

## 技能（Skill）

参考 Anthropic Agent Skills 的渐进披露设计：一个技能 = `data/skills/<名字>/` 下的一个文件夹，必需 `SKILL.md`（开头 frontmatter 写 `name` / `description`，正文是给模型的工作指令），可选 `references/` 细分文档。分层披露控制上下文成本——系统提示只常驻「名字 + 描述」清单；模型判断任务命中后按需调四个技能工具：

- `read_skill`：读技能完整指令；指令指向细分文档时再调 `read_skill_file`（只读文本文件、路径限技能目录内）
- `write_skill_file`：把工作文件（如 `diagram.json`）写进技能目录——模型没有写其他位置的权限
- `run_skill_script`：在技能目录里执行 `.py` 脚本（工作目录 = 技能目录，产物落在这里；超时默认 60s 最长 120s、输出截断；子进程强制 UTF-8 防 Windows GBK 乱码）

- 添加技能：把文件夹放到服务器 `data/skills/`，管理面板「技能」分页点「重新加载」（毫秒级生效，无需重启；`SYSTEM_PROMPT` 与技能清单每轮对话现取，启停/删除下一轮提问即生效）
- 管理：设置弹窗「技能」分页——列表、查看文件、启停、删除；停用名单存数据库 `app_settings` 表
- 示例技能：`architecture-diagram`（画 Excalidraw 架构图，排版/渲染脚本需要 `pillow`）放 `data/skills/` 使用；`app/skills/builtin/` 内置示例机制保留但默认为空（首启落地、删除记墓碑的逻辑不变）
- 护栏：清单最多 64 个技能、描述截 200 字、正文截 16000 字符、文件读取截 30000 字符、单次写入截 20 万字符；SKILL.md 与 references/、scripts/、assets/ 对模型只读；坏技能（缺 SKILL.md / 缺 description）如实标注不炸对话

frontmatter 用简易单行解析（不引入 YAML 依赖）；技能内容等于管理员放进来的指令，添加技能只能操作服务器目录，管理接口全部 `current_admin`。

## 配置

环境变量配置都在 `.env`（对应 `app/config.py`，全部字段见 `.env.example`）：

| 变量 | 作用 |
|---|---|
| `DEEPSEEK_API_KEY` | 模型 API Key（必填） |
| `AUTH_SECRET` | JWT 签名密钥（必填，长随机串） |
| `ASSISTANT_NAME` | 助手名字：网页标题、登录页、顶栏 |
| `SYSTEM_PROMPT` | 系统提示词（助手的人设与行为都由它决定） |
| `ADMIN_EMAILS` | 管理员邮箱名单，逗号分隔，不区分大小写 |
| `HOST` / `PORT` | 监听地址，默认 `127.0.0.1:3000` |

管理员能在网页上随手改的开关（开放注册、允许访客）不在 `.env`——存数据库 `app_settings` 表，见「系统」设置分页。

## 用户身份与管理

三种身份，登录后走 `GET /me/info`（返回 email / role / name），Web 顶栏显示对应徽章：

- **admin**：邮箱在 `ADMIN_EMAILS` 名单里
- **member**：普通注册用户
- **guest**：访客账号（`POST /auth/guest` 免注册创建，限 1 个会话、5 次对话）

管理员（网页右上角「设置」）：

- **用户分页**：列表、添加、改名、改密码、删除（不能删自己；删除级联删该用户的聊天和消息）
- **系统分页**：开关「开放注册」「允许访客进入」——关闭注册后 `/auth/register` 返回 403，登录页隐藏注册页签
- **MCP / 日志分页**：见 [mcp.md](mcp.md)
- **技能分页**：见上文「技能（Skill）」

登录 `POST /auth/jwt/login`（表单）多带一个 `remember_me` 字段：勾了签 30 天令牌，没勾 1 小时。管理员建号走 `app/services/accounts.py` 直接写库，绕过注册接口的邮箱可达性校验（内网 / 离线环境也能建号）。

## 对话接口与 SSE

- `POST /messages`：发消息，新开聊天
- `POST /chats/{id}/messages`：在已有聊天里续聊；同路径 GET 拉历史消息
- `DELETE /chats/{id}`：删除聊天（连同里面的消息；别人的 403、不存在的 404、这一轮还在生成 409）
- `GET /chats`：名下聊天列表
- `GET /chats/intro`：新会话欢迎语（自我介绍 + 可用能力清单）

新会话欢迎语：点「新聊天」（或登录后没有进行中的聊天）时，AI 气泡先自我介绍并列出当前可用的已连接 MCP 服务与启用的技能（分区标题用思考过程面板同款图标 🔌 / 📖；内置工具不列——免 Key 工具模型自动调用）。内容由服务端按运行时真实状态组装（不经过模型——列出来的就是模型真能拿到的，准确、零 token），前端空屏即时渲染；会话真正创建（发首条消息）时同一份内容落库为第一条助手消息，重开聊天照常显示，但不进模型上下文（`kind=intro` 的消息在组装模型历史时被跳过），不占对话 token。

模型按 token 流式输出，客户端拿到的 SSE 事件依次是：先 `chat`，再多次 `token`（文本增量）和 `step`（思考过程步骤），最后 `done`。

`step` 事件是模型这轮的思考过程：每调一个工具发两条——`tool_call`（带 `kind`：`skill`=技能 / `mcp`=MCP 服务 / `tool`=内置工具，`target` 是技能名或服务名，`args` 是参数摘要）和 `tool_result`（带 `ok` 与返回摘要）。网页聊天窗口把步骤收在回答上方的「思考过程」折叠面板里实时展示；步骤不落库，重开聊天只显示最终回复。
