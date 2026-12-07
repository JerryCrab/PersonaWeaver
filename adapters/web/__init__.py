# 公开 WebServer 类；导入不实例化 HTTPServer，因此不绑定监听端口。
"""本地管理适配器，导入不会启动监听。"""
from .server import WebServer
