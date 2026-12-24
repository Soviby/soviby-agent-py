"""全局日志：项目里唯一的日志出口，模式对齐 mini-sql-mcp 仓库（server/logger.py）。

参考仓库是 stdio 型 MCP 服务器，stdout 被协议占用，日志落 log.txt 文件；
本项目是 HTTP 服务，stdout 没有协议占用，统一打到 stdout（docker logs 可见）。

用法：
- 模块顶部 `logger = logging.getLogger(__name__)`，用 logger.info/warning/error 打日志；
- 需要归属标签时用 `extra={"server": 名字}`（app/mcp 的环形缓冲会读它）；
- 不要再用 print 打日志。入口装一次：app.main 的 main() 调 setup_logging()。
"""

import logging
import sys

_FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"


def setup_logging(level: int = logging.INFO) -> None:
    """把日志输出装到 stdout 上。幂等：root 已有 handler 时不重复装（basicConfig 语义）。"""
    logging.basicConfig(level=level, format=_FORMAT, stream=sys.stdout)
