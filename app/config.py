"""整个应用的配置。密钥都从环境变量或 .env 来，不写进代码。"""

from functools import lru_cache

from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    deepseek_api_key: str = Field(min_length=1)
    auth_secret: str = Field(min_length=1)

    # 服务监听地址和端口。手机真机要访问就把 .env 里 HOST 改成 0.0.0.0
    host: str = "127.0.0.1"
    port: int = 3000

    # 助手名字：登录页标题、网页标题、顶栏都显示它（网页从 /app/info 拿）
    assistant_name: str = "AI 小助手"
    # 系统提示词：助手的人设和行为都由它决定，改这里或 .env 的 SYSTEM_PROMPT
    system_prompt: str = "你是AI 助手，用简体中文回答，回答准确、简洁；不确定的事情就说不确定，不要编造。"
    # 管理员名单：邮箱逗号分隔，不区分大小写。管理接口（现在只有 /admin/config，以后的配置权限都挂在这后面）只对名单里的邮箱开放
    # NoDecode：.env 的值不做 JSON 解析，原样字符串交给下面的 validator 拆
    admin_emails: Annotated[list[str], NoDecode] = []

    @field_validator("admin_emails", mode="before")
    @classmethod
    def _split_admin_emails(cls, value: object) -> object:
        # .env 里逗号分隔的写法（pydantic 默认只认 JSON 数组）
        if isinstance(value, str):
            return [item.strip().lower() for item in value.split(",") if item.strip()]
        return value

# @lru_cache 他等于也是给函数加了一层代理模式： 他等于是对函数返回值做一次缓存，重复调用 get_settings时只有第一次是正儿八经去执行Settings,后续都直接返回缓存结果
@lru_cache
def get_settings() -> Settings:
    # 这个大家可以理解为 new Settings, py没有 new 关键字， 反正也挺奇葩的
    return Settings()
