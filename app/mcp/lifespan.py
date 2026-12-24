"""MCP 子系统的应用生命周期：连接慢，启动后台化；关停先杀启动任务再断开。

main.py 只挂编排（其 _AppLifespan 协议对象），MCP 的启停细节都收在这里：

1. start()：把 manager.start()（逐个连接所有服务，每个最长 timeout+5 秒）丢进
   asyncio 后台任务，立即返回——端口先开始监听，MCP 在后台慢慢连，
   连接失败只记日志不影响应用启动；
2. stop()：关停三步——取消启动任务 → 等它真正结束 → manager.stop() 断开全部
   连接（stdio 子进程收尸）。顺序不能换：start 的连接路径不全程持 manager 的
   _op_lock，若不先取消，可能「stop 刚断完、还在跑的 start 又连回去」，
   进程退出时留下孤儿连接。
"""

import asyncio

from app.mcp.manager import manager


class McpLifespan:
    """manager 的启动/关停外壳：start 丢后台立即返回，stop 有序收尾（幂等）。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(manager.start(), name="mcp-start")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass  # 正常取消路径：取消是 stop 自己请求的，吞掉即可
            except Exception:
                pass  # start() 自身 bug：关停阶段不拦 manager.stop() 清理
        await manager.stop()


# 模块级单例：main.py 的应用 lifespan 编排它
mcp_lifespan = McpLifespan()
