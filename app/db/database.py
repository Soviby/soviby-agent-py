"""连接和初始数据。库文件在仓库 data/ 目录下（运行时数据统一放 data/，与代码分离）。"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends
from fastapi_users.db import SQLAlchemyUserDatabase
from sqlalchemy import event, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.models import Base, User

# 运行时数据统一放仓库根 data/（代码进 git 与镜像，数据只留 data/：gitignore 整目录忽略 + NAS 整目录挂载）
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)  # SQLite 不会自建父目录，导入时先建好
DB_PATH = DATA_DIR / "agent.sqlite"
DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH}"

db_instance = create_async_engine(DATABASE_URL)  # 你可以理解为db实例
get_unit_work = async_sessionmaker(db_instance, expire_on_commit=False)  # unit of work react源码 peformunitofwork
# 一次对数据库的行为可以被视作是一个工作单元，里面可以有多次 sql 变动 ， 最终由 commit 去提交变动
# gorm 直接操作 db 实例 包括 node 也是直接操作 db 实例 ： 你写更新代码 更新到 unitofwork , 批量提交本次 unitofwork


def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    # 初始化sqlite的一些配置
    # foreign_keys 和 busy_timeout 每次新建连接都是关的。journal_mode=WAL 写进库文件。
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA busy_timeout = 5000")
    cursor.execute("PRAGMA journal_mode = WAL")
    cursor.close()


# 监听事件 ： 当数据库成功连接的时候 要去初始化数据库配置
# 链接  会话 线程池 事务等等机制
event.listens_for(db_instance.sync_engine, "connect")(_sqlite_pragmas)


def _add_missing_columns(sync_conn) -> None:
    # create_all 只建新表，不改旧表：老库缺的新列在这里补（SQLite 的 ALTER TABLE 只能加列，正好够用）
    insp = inspect(sync_conn)
    # 注意表名是单数 user（fastapi-users 的基类定的），不是 users
    if "user" not in insp.get_table_names():
        return
    columns = {item["name"] for item in insp.get_columns("user")}
    if "name" not in columns:
        sync_conn.execute(text("ALTER TABLE user ADD COLUMN name VARCHAR"))
    if "is_guest" not in columns:
        sync_conn.execute(text("ALTER TABLE user ADD COLUMN is_guest BOOLEAN DEFAULT 0 NOT NULL"))


async def init_db() -> None:
    # ----- 建表
    conn = await db_instance.connect() # 事务 工作单元的包装器  向 SQLAlchemy 的连接申请一条链接，这个连接就是直接操作数据库 会直接开启一个事务
    # 当我们确定某些行为或者操作是固定执行且不会更改的时候，你可以使用这个
    try:
        # 只要执行create all 就等于其他语言的 migrate
        await conn.run_sync(Base.metadata.create_all) # createall create table 的 sql
        await conn.run_sync(_add_missing_columns)  # 老库补列
        await conn.commit()
    finally:
        await conn.close()
    # ----- 建表



# asynccontextmanager 他会把函数拆成 多 节， 通过 yield来暂停并让出对应的 yield 后续的参数
@asynccontextmanager
async def connect() -> AsyncGenerator[AsyncSession, None]:
    db = get_unit_work()  # session maker 构建一个工作单元
    # 我们不用再任何地方都去写 commit 和 rollback 以及 close 代码
    try:
        yield db  # yield 生成器generater 他是另一种卡住函数的办法 return 把 db 返回出去 跟普通 return作用类似， 但是最终效果不一样 yield中文叫做暂时让出db.get db.insert
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    finally:
        await db.close()


# fastapi
async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    db = get_unit_work()
    try:
        yield db
    finally:
        await db.close()


async def get_user_db(db: AsyncSession = Depends(get_async_db)):
    yield SQLAlchemyUserDatabase(db, User)
