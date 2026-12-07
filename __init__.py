"""PersonaWeaver 的 DeepSeekRP 兼容包。

OlivOS 通过导入 ``DeepSeekRP`` 后检查 ``main`` 属性来发现插件入口。使用
PEP 562 惰性属性，既满足该发现机制，又避免核心测试导入时强制加载 OlivOS。
"""

import importlib


# 供宿主属性发现调用：仅 main 名称触发 main 模块导入并缓存；其他名称抛 AttributeError。
def __getattr__(name):
    if name == "main":
        module = importlib.import_module(f"{__name__}.main")
        globals()[name] = module
        return module
    raise AttributeError(name)


__all__ = ["main"]
