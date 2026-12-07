# OlivOS 薄桥

从 personaweaver-olivos.zip 安装，宿主 Python 需 websockets==16.1.1。设置 PW_BRIDGE_TOKEN、PW_BRIDGE_URL，独立本体后台启用 bridge 并配置对应 bot/scope adapter=olivos。

插件重载/停止只关闭桥，不关闭本体。入站为有界内存待确认队列，宿主崩溃可能丢失未确认输入，不承诺离线绝不丢消息。出站使用长期 bot_info/Proc 能力，本地 SQLite 先登记 unknown，再调用宿主。只确认入队，不能报告平台 confirmed。
