"""DeepSeek。用 OpenAI 的 chat 接口，地址换成 DeepSeek 的。"""

import httpx
import openai

from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from app.config import get_settings

MODEL = "deepseek-flash"
BASE_URL = "https://api.deepseek.com"


class ChatDeepSeek:
    def __init__(self, model: str = MODEL, *, api_key: str | None = None, base_url: str = BASE_URL) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url

    def pydantic_model(self) -> OpenAIChatModel:
        key = self.api_key or get_settings().deepseek_api_key
        # DeepSeek 不接受 OpenAI 的 strict tool，也不接受 allowed_tools。
        profile: OpenAIModelProfile = {
            "openai_chat_supports_allowed_tools": False,
            "openai_supports_strict_tool_definition": False,
        }
        settings: ModelSettings = {"extra_body": {"thinking": {"type": "disabled"}}}
        # 超时兜底：openai SDK 默认 600 秒超时，DeepSeek 偶发挂起时一轮要吊 10 分钟——
        # SSE 期间无任何输出，浏览器发送按钮一直锁死。这里是空闲超时。流式下相邻两个
        # chunk 间隔不超 60 秒即可，正常长回答不受影响。
        client = openai.AsyncOpenAI(
            base_url=self.base_url,
            api_key=key,
            timeout=httpx.Timeout(60.0, connect=10.0),
        )
        return OpenAIChatModel(
            self.model,
            provider=OpenAIProvider(openai_client=client),
            profile=profile,
            settings=settings,
        )
