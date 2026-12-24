"""MCP 日志：标准 logging + 管理面板环形缓冲，双通道同一份记录。

- stdout 通道：app.mcp.* 命名空间的 logger 记录沿层级冒泡到 root，
  由 app/logger.py 的 setup_logging() 统一打到 stdout（容器里 docker logs 可见）；
- 缓冲通道：本模块把环形缓冲作为 Handler 挂在 "app.mcp" logger 上，
  管理员设置面板「实时日志」轮询的 /admin/mcp/logs 读的就是这份。

每行带自增序号 seq，前端带着「我收到第几行」来问，只回新行——轮询也能做到实时。
调用方不直接用本模块：各自模块 `logging.getLogger(__name__)` 打日志，
哪个服务的日志用 `extra={"server": 名字}` 标注（缺省 "-" 表示全局）。
"""

import itertools
import logging
from collections import deque
from dataclasses import dataclass

# 管理面板只认这三档（MCP 协议的 notice/alert 等在 manager 里已先归一）
_LEVEL_OF = {
    logging.INFO: "info",
    logging.WARNING: "warn",
    logging.ERROR: "error",
    logging.CRITICAL: "error",
}


@dataclass(frozen=True)
class McpLogLine:
    seq: int
    ts: float
    level: str  # info / warn / error
    server: str  # 哪个 MCP 服务；"-" 表示全局（配置加载这类）
    message: str


class McpLogBuffer(logging.Handler):
    """挂在 "app.mcp" logger 上的环形缓冲：收本包的日志记录，供管理接口轮询。"""

    def __init__(self, maxlen: int = 1000) -> None:
        super().__init__(level=logging.INFO)
        self._lines: deque[McpLogLine] = deque(maxlen=maxlen)
        self._seq = itertools.count(1)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = McpLogLine(
                next(self._seq),
                record.created,
                _LEVEL_OF.get(record.levelno, "info"),
                str(getattr(record, "server", "-")),
                record.getMessage(),
            )
            self._lines.append(line)
        except Exception:
            self.handleError(record)

    def since(self, seq: int, limit: int = 300) -> list[McpLogLine]:
        """取序号大于 seq 的行（最老的先出）；缓冲区被截断时最老的部分自然取不到。"""
        if seq < 0:
            seq = 0
        return [item for item in self._lines if item.seq > seq][-limit:]

    def latest_seq(self) -> int:
        return self._lines[-1].seq if self._lines else 0


# 环形缓冲挂在 "app.mcp" 命名空间：本包所有 logger 的记录都进缓冲，
# 同时继续冒泡到 root 由 setup_logging() 打 stdout，两条路同一份。
# 显式设 INFO：即使入口还没调 setup_logging()（如单独直测），缓冲也能收到。
mcp_log = McpLogBuffer()
_mcp_logger = logging.getLogger("app.mcp")
_mcp_logger.setLevel(logging.INFO)
_mcp_logger.addHandler(mcp_log)

# 技能管理（app/skills/）的日志也进同一份缓冲：管理面板「日志」分页一起看
_skills_logger = logging.getLogger("app.skills")
_skills_logger.setLevel(logging.INFO)
_skills_logger.addHandler(mcp_log)
