# 加一个工具的固定流程

什么时候看：实际要给助手加一个新工具（或改既有工具）时，照这七步走。规范铁律见 SKILL.md；目录地图、接口事实、坑清单见 coding-standard.md。

## 七步

1. **读现状**：先看 `app/tools/` 已有工具与 `common.py` 有什么可复用，再动手。
2. **写文件**：新建 `app/tools/<职责>.py`，照 `ip_location.py` 的样子写函数 + `@tools.action("给模型看的说明")` + `Annotated[..., Field(description=...)]`。多个工具共用一次外部服务的，可以像 `weather.py` 那样带模块内私有 helper（`_geocode` 等）。
3. **接线**：`app/tools/__init__.py` 的「工具模块导入」处补一行 `from app.tools import <职责>  # noqa: F401`。装饰器靠导入执行，漏了这行工具不会注册。
4. **语法**：`uv run python -m compileall -q app`（无输出即过）。它只查语法不查 import，接线错误靠下一步暴露。
5. **直测**：确认注册 + 跑工具函数正反用例：

   ```bash
   uv run python -c "from app.tools import tools; print([t.name for t in tools.functions])"
   uv run python -c "from app.tools.<职责> import <工具函数>; print(<工具函数>(...))"
   ```

   用例至少覆盖：正常参数、缺参（走默认/自动路径）、非法参数（应返回可读文案而不是抛异常）。
6. **冒烟**：真实让模型调一次工具：

   ```bash
   PORT=3110 uv run soviby-agent-py        # 起服（后台跑，日志落盘）
   curl -s -X POST http://127.0.0.1:3110/auth/register -H 'Content-Type: application/json' \
        -d '{"email":"<测试号>@gmail.com","password":"<密码≥8位>"}'
   TOKEN=$(curl -s -X POST http://127.0.0.1:3110/auth/jwt/login \
        -H 'Content-Type: application/x-www-form-urlencoded' \
        -d "username=<测试号>@gmail.com&password=<密码>" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
   curl -sN -X POST http://127.0.0.1:3110/messages -H "Authorization: Bearer $TOKEN" \
        -H 'Content-Type: application/json' -d '{"text":"<让模型必须用这个工具的问题>"}' -m 150
   ```

   SSE 事件是 `chat` → `token`×N → `done`，**以 done 事件内容断言**（回答含实测数据=工具真被调了）；服务端日志的「调用 tools」行是块缓冲，刷得晚，只作旁证。临时文件放 `C:/Users/Soviby/AppData/Local/Temp`，别放 `/tmp`（Windows python 读不到）。
7. **提交**：按 AGENTS.md——`git add` 只加本次相关文件，标题一行 + 正文「改动 / 为什么 / 验证」；push 等用户明确说「同步」。

## 改既有工具时

同样走七步，但第 2 步改为改对应文件；注意工具名=函数名，**不要改函数名**（模型按名字调用，改名等于换了工具）；行为变化要同步更新 `@tools.action` 的描述。
