"""工具注册表：装饰器把普通函数变成交给模型的工具。"""

from collections.abc import Callable
from typing import Any

from pydantic_ai import Tool

# 非常庞大的一个 description 对象 是不是没了  { arguments: { type: string } } 我们在第一节课里就说过 类型注解
class Tools:
    def __init__(self) -> None:
        self.functions: list[Tool[Any]] = []

    # 所以我们可以在actions内部通过 self.functions
    # 我们之前说过装饰器本质上就是代理模式 ，然后他是劫持你的函数返回一个新的函数
    def action(self, description: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            # 往 self.functions里传入了一个 pydantic 对象
            self.functions.append(Tool(fn, takes_ctx=False, name=fn.__name__, description=description or None))
            return fn

        return decorator

# 最终 tools.functions里会有 N 个 pydantic 的 tool 对象， 我们之前说过你写的这些类型注解都会被放到__annotations_字段上

# 全局唯一的注册表实例：各工具模块从这里拿 tools.action 注册自己，agent_loop 只认这一个实例
tools = Tools()
