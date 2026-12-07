# OlivOS 薄桥

只持有长期 bot/Proc 发送能力、序列化入站和本地交付去重库。
不传入站 event，不打开本体业务库，不在 init/reload/save/stop 启停本体。
当前公开 send 只证明宿主入队，回执必须 unknown。
修改后需在实际部署时完整重载薄桥；本次开发不启动旧宿主。
