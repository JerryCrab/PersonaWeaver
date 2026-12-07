"""OlivOS 薄桥入口；本体由独立 CLI 管理。"""
from .adapters.olivos.thin import OlivOSAdapter
_adapter = None


def _get():
    global _adapter
    if _adapter is None:
        _adapter = OlivOSAdapter()
    return _adapter


class Event:
    @staticmethod
    def init(plugin_event, Proc):
        _get()

    @staticmethod
    def group_message(plugin_event, Proc):
        import OlivOS
        return _get().handle(plugin_event, True, Proc, OlivOS)

    @staticmethod
    def private_message(plugin_event, Proc):
        import OlivOS
        return _get().handle(plugin_event, False, Proc, OlivOS)

    @staticmethod
    def group_message_sent(plugin_event, Proc):
        return None

    @staticmethod
    def save(plugin_event, Proc):
        global _adapter
        if _adapter:
            _adapter.close(); _adapter = None

    stop = save
    exit = save
