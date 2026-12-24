import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from app.config import get_settings
from app.db import init_db
from app.logger import setup_logging
from app.routers import register

# fastapi 你可以理解为是 node 里面的 hono 和 golang 里的 gin 
# 都是web框架 帮你处理进来的 http请求或者各类请求

# MCP 服务（外部工具）随应用启停：启动后台化/关停收尾都在 app/mcp/lifespan.py，这里只编排
from app.mcp.lifespan import mcp_lifespan
# 技能目录扫描（毫秒级，直接等完）：技能清单第一轮对话就要用
from app.skills.manager import manager as skill_manager


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # 应用生命周期编排入口：这里只调各子系统的启停，细节各归各家（MCP 见 app/mcp/lifespan.py）
    mcp_lifespan.start()  # 后台连接，端口立即监听；连不上只记日志不影响启动
    await skill_manager.start()
    yield  # 服务期：uvicorn 监听端口、聊天、管理面板都在这一行挂起期间发生
    await mcp_lifespan.stop()


app = FastAPI(lifespan=_lifespan)
register(app) # 注册要监听的请求信息吧 /login /logout

# web/ 目录就是客户端（html + css + js，没有构建步骤），由服务端自己托管。
# 挂在 "/" 上：API 路由先注册先进路由表，剩下的路径才落到静态文件，
# 所以 /chats /auth 这些接口不会被静态目录挡住。
WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class RevalidatingStaticFiles(StaticFiles):
    """静态资源响应统一加 Cache-Control: no-cache：浏览器每次使用前都拿 ETag 找服务端校验。

    没改 -> 304 一瞬间；改了 -> 立刻拿到新文件。默认的启发式缓存曾让浏览器拿着旧 css/js
    不放（HTML 已经是新的、样式脚本还是旧的，界面半新半旧），前端改动看起来像没生效。
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response
if WEB_DIR.is_dir():
    app.mount("/", RevalidatingStaticFiles(directory=WEB_DIR, html=True), name="web")


async def _serve(host: str, port: int) -> None:
    await init_db()
    # uvicorn类似于 node 里 你用的app.listen() 或者你写过 golang 的话 类似于 net http的 listenAndServe
    # app.main:app 代表的是 app目录下的main.py的 app变量
    # 监听127.0.0.1 3000  router controller 
    # 监听地址和端口从 .env 的 HOST/PORT 来，默认 127.0.0.1:3000；手机真机访问把 HOST 改成 0.0.0.0
    config = uvicorn.Config("app.main:app", host=host, port=port)
    server = uvicorn.Server(config)
    await server.serve()


def main() -> None:
    setup_logging()
    logger = logging.getLogger(__name__)
    try:
        settings = get_settings()
    except ValidationError as error:
        missing = ", ".join(str(item["loc"][0]).upper() for item in error.errors())
        logger.error("缺少配置：%s。复制 .env.example 为 .env 再填。", missing)
        raise SystemExit(1) from error
    asyncio.run(_serve(settings.host, settings.port))
