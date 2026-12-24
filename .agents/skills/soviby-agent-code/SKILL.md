---
name: soviby-agent-code
description: soviby-agent-py 的代码规范与 Agent 工具开发工作流。在本仓库写/改 app/ 代码、加工具（tools）、重构或排障时使用：工具一律放 app/tools/（一个工具一个文件、复用代码进 common.py、只返回字符串不抛异常）、零新增依赖优先标准库、改完跑 compileall + 3110 真实 SSE 冒烟、做完即提交（push 等用户明确说）。触发词：加工具、写个工具、改 tools、加个 tools、重构 app、代码规范。
---

# soviby-agent-py 代码规范

仓库 = FastAPI（`app/`）+ Pydantic AI（agent_loop）+ DeepSeek + 原生静态前端（`web/`，无构建）。
提交纪律与自测基准以仓库根 **AGENTS.md** 为权威（做完即提交、push 必须等用户明确说「同步」、提交信息三要点、红线），本技能只做代码结构规范，不与它重复。

## 铁律

1. **工具全放 `app/tools/`**：一个工具一个文件（如 `ip_location.py`、`weather.py`），文件名=工具职责；注册表在 `app/tools/registry.py`（全局实例 `tools`），不要在 `app/tools/` 之外再放工具。
2. **注册方式**：普通函数 + `@tools.action("给模型看的说明")`，参数说明写在 `Annotated[..., Field(description=...)]` 上；工具名=函数名（snake_case）。写完必须在 `app/tools/__init__.py` 的「工具模块导入」处补一行——装饰器靠导入执行，漏了就不注册。
3. **工具只返回字符串**；出错返回人话文案（用 `common.error_text` 压异常），绝不抛异常——异常会打断 SSE 对话流。
4. **复用代码只进 `app/tools/common.py`**（现有 `http_get_json`：带超时与 UA 的 GET+JSON 解析），工具模块从那里拿，不复制粘贴。
5. **零新增依赖为默认**：优先标准库（urllib 而不是 httpx）。确需加依赖：说明理由 → `uv lock`/`uv sync` → NAS 离线构建的 requirements-docker.txt 由 uv export 重新生成（部署见 soviby-agent-deploy 技能）。
6. **工具描述要写全**：什么时候调、参数怎么传、和哪个工具成链路。例：`query_weather` 描述里写明「用户没说城市先调 query_ip_location」——模型自动串联全靠描述，真实 SSE 已验证有效。
7. **行尾 CRLF**：`app/` 老文件是 CRLF（README.md、docs/ 与 app/mcp/ 是 LF）。多行 Edit 会撞行尾（报 workspace_edit_match_not_found），改用单行锚点 Edit 或 python 字节级锚点替换；新 app 文件 Write 后统一转 CRLF（docs/ 随现状用 LF）。

## 流程总览

加一个工具：读现状 → 写 `app/tools/<职责>.py` → `__init__.py` 接线 → compileall → 直测注册表与正反用例 → 3110 真实 SSE 冒烟（以 done 断言）→ 按 AGENTS.md 提交。逐步命令与断言细节 → [references/add-tool.md](references/add-tool.md)。

## 参考索引

| 文件 | 什么时候看 |
|---|---|
| [references/add-tool.md](references/add-tool.md) | **实际加/改工具时照着走**——七步流程、直测与冒烟的现成命令 |
| [references/coding-standard.md](references/coding-standard.md) | 排障时、写非工具代码（路由/服务/库表/配置）前——目录地图、接口事实、已知坑清单 |
