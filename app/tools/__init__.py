"""全部工具都放在这个包里：一个工具一个文件，说明写在 @tools.action 里，参数说明写在 Field 上。

要加工具：新建 `app/tools/<职责>.py`，写一个普通函数用 @tools.action("给模型看的说明") 装饰
（tools 实例从 app.tools.registry 来），再到下面「工具模块导入」处补一行。
装饰器会在模块被导入时自动执行，tools.functions 里就是交给模型的全部工具。
"""

from app.tools.registry import Tools, tools

# 工具模块导入：@tools.action 装饰器在这一步执行，把函数注册进 tools.functions。
# 新加了工具文件，记得在这里补一行。
from app.tools import ip_location  # noqa: F401
from app.tools import project_source  # noqa: F401
from app.tools import skills  # noqa: F401
from app.tools import weather  # noqa: F401

__all__ = ["Tools", "tools"]
