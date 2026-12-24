# 已知坑与排障顺序

**什么时候看**：MCP 连不上、工具没出现在模型里、实时日志报错、或冒烟不过时。

## 排障顺序（连不上时）

1. 面板状态卡的 `error` 字段（也是 `/admin/mcp` 返回）——「连接超时」→ 调大 `timeout`；「命令不存在」→ command 不在 PATH；`ExceptionGroup`/`Connection closed` → 服务进程没起来或启动即崩，先在应用外直测（smoke.md §1）。
2. 实时日志：连接失败 30 秒后会自动重连（每次写 warn 日志），也可「重新加载」立即重试。
3. 连上了但模型不用：确认工具名前缀（`服务名_工具名`）与对话里点名一致；工具名超 64 字符会被跳过（日志有警告）。
4. stdio 型确认子进程运行时存在——NAS 容器里只有 python3，node/npx 服务要换基础镜像或改用 HTTP 型。

## 已知坑（现象 → 对策）

- **中文炸连接（Windows stdio 必踩）**：python 子进程接管道时 stdout 默认 GBK，工具描述带中文则客户端 UTF-8 解码炸掉读循环——症状是 initialize（纯 ASCII）能过、tools/list（带中文）必挂。对策：服务端显式 `sys.stdout.buffer.write(…encode("utf-8"))`；manager 已默认给子进程注入 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`（用户 env 同名可覆盖）。
- **调试时脚本整体挂死**：fastmcp 的会话在 anyio 任务组里，`asyncio.wait_for` 取消可能吞不掉，整个脚本挂到超时。调试脚本结尾用 `os._exit(0)` 硬退出 + 后台看门狗 `os._exit(9)`，别指望优雅收尾。
- **`server/discover` 回 -32601 是正常的**：fastmcp 4.2 连接前先发协议发现请求，服务器不支持就回 method not found，客户端自动回退到 initialize；协议版本按客户端请求的回显即可（当前 2025-11-25，回 2025-06-18 也兼容）。
- **连接生命周期是引用计数**：manager 启动时 `__aenter__` 常驻（running_count=1），Agent 每轮对话 enter/exit 只是计数加减不会重连断开；不要在请求路径里自己再 enter 一份。
- **`.gitignore` 写裸 `mcp` 会误伤 `app/mcp` 代码包**（无锚定模式匹配任意层级同名目录）→ 必须写 `/mcp` 只忽略根目录运行时文件夹。
- **前端长文本撑破弹窗**：设置弹窗的 grid 链条上，nowrap 文本（配置路径、命令行）的 min-content 会把容器顶出屏幕 → 相关 grid 已显式 `grid-template-columns: minmax(0, 1fr)`（settings-modal / mcp-server-list / mcp-row），新增长文本区块照做。
- **后台任务 stdout 块缓冲**：断言以 `/admin/mcp` 返回与 SSE `done` 内容为准，服务端日志只作旁证；Git Bash 的 `/tmp` 与 Windows python 不互通，临时文件放 `C:/Users/Soviby/AppData/Local/Temp`。
- **面板实时日志只收 `app.mcp` 命名空间**：环形缓冲（app/mcp/log.py）作为 Handler 挂在 "app.mcp" logger 上，server 归属用 `extra={"server": 名字}` 标注，别的命名空间的日志不会进面板；全项目日志统一走 app/logger.py（logging 标准库，模式参考课件包 code/mini-sql-mcp 的 server/logger.py），代码里不再 print。
- **管理接口返回的 env/headers 是打码值**（`******`）：PATCH 提交时服务端自动用旧值还原，前端不需要（也不应该）回显真实密钥。
