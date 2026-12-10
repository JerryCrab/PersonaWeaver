"""后台参数元数据；表单与校验使用同一闭集范围。"""
from .config import DEFAULT
RANGES={
 'model.context_window':(512,1048576),'model.max_tokens':(512,65536),'model.max_output_tokens':(512,393216),
 'rotation.target_tokens':(2048,1048576),
 'execution.extract_output_tokens':(512,65536),'execution.summary_output_tokens':(512,32768),
 'execution.stream_idle_seconds':(1,1800),'execution.chat_deadline_seconds':(1,7200),'execution.extract_deadline_seconds':(1,7200),'execution.summary_deadline_seconds':(1,7200),'execution.rpc_timeout_seconds':(1,120),'execution.cancel_grace_seconds':(1,60),
 'media.describe_threshold':(1,600),'media.cache_bytes':(1048576,4294967296),
 'media.single_image_bytes':(1024,33554432),'media.message_image_bytes':(1024,33554432),'media.request_body_bytes':(1048576,50331648),'media.download_timeout_seconds':(1,300),
 'transport.ws_max_bytes':(4194304,134217728),'transport.ipc_max_bytes':(4194304,134217728),
 'rotation.soft_percent':(10,94),'rotation.hard_percent':(11,95),'rotation.reserve_tokens':(256,100000),
 'rotation.summary_max_chars':(100,30000),'rotation.media_count':(1,600),'rotation.media_bytes':(1024,67108864),'rotation.queue_capacity':(1,10000),
 'recall.every_messages':(1,1000),'recall.interval_seconds':(0,86400),'recall.distance_tokens':(1,1000000),'recall.distance_messages':(1,100000),'recall.limit':(1,50),
 'bridge.port':(0,65535),'web.port':(0,65535),'web.worker_count':(1,16),'web.queue_capacity':(1,256),'web.request_timeout_seconds':(1,60),'web.max_body_bytes':(1024,4194304),
 'web.auth.max_failures':(1,1000),'web.auth.lockout_seconds':(1,604800),'web.auth.absolute_timeout_seconds':(1,604800),'web.auth.idle_timeout_seconds':(1,604800)}
LABELS={
'describe_threshold':'单条图片内部描述阈值（大于才触发）','cache_bytes':'受管图片缓存容量 / bytes',
'execution':'阶段输出与期限','media':'原图与请求体','transport':'平台与进程传输','max_output_tokens':'模型最大输出能力 / token','target_tokens':'日常会话目标 / token','extract_output_tokens':'提取输出（含 reasoning）/ token','summary_output_tokens':'总结输出（含 reasoning）/ token','stream_idle_seconds':'模型流空闲期限 / 秒','chat_deadline_seconds':'普通执行总期限 / 秒','extract_deadline_seconds':'提取阶段总期限 / 秒','summary_deadline_seconds':'总结总期限 / 秒','rpc_timeout_seconds':'管理短 RPC 等待 / 秒','cancel_grace_seconds':'取消确认宽限 / 秒','single_image_bytes':'单张原图 / bytes','message_image_bytes':'单消息原图合计 / bytes','request_body_bytes':'完整模型请求 JSON / UTF-8 bytes','download_timeout_seconds':'原图下载超时 / 秒','ws_max_bytes':'平台 WS 入站 / bytes','ipc_max_bytes':'本体到 dsh JSONL 单行 / bytes',
'enabled':'全局接纳开关','version':'配置合同版本（固定）','rotation':'上下文与提取','recall':'记忆召回','model':'模型路由','napcat':'NapCat 连接','bridge':'OlivOS 薄桥','permissions':'管理权限','web':'管理服务',
'protocol':'协议（当前仅 Responses）','base_url':'模型 API 根地址（追加 /responses）','id':'真实模型 ID','api_key_env':'API 凭据环境变量名','context_window':'模型硬窗口 / token','max_tokens':'普通聊天输出（含 reasoning）/ token',
'soft_percent':'日常目标提取软水位 / %','hard_percent':'日常目标停止硬水位 / %','reserve_tokens':'提取提示预留 / token','summary_max_chars':'总结上限 / 字符','media_count':'上下文图片上限 / 张','media_bytes':'累计上下文原图 / bytes','queue_capacity':'队列容量 / 项',
'every_messages':'每 N 条消息召回','interval_seconds':'定时召回间隔 / 秒（0 关闭）','distance_tokens':'刷新距离 / token','distance_messages':'刷新距离 / 消息','limit':'单次召回上限 / 条',
'url':'OneBot 正向 WS 地址','token_env':'鉴权凭据环境变量名','bot_id':'机器人 QQ 身份','port':'监听端口（0 随机）','master_accounts':'主控账号标识 / 每行一项','host':'回环监听地址（固定）','worker_count':'HTTP 工人数','request_timeout_seconds':'请求超时 / 秒','max_body_bytes':'请求体上限 / 字节','max_failures':'登录失败次数','lockout_seconds':'锁定 / 秒','absolute_timeout_seconds':'登录绝对有效期 / 秒','idle_timeout_seconds':'登录空闲有效期 / 秒'}


def fields():
    result=[]
    def walk(value,path=''):
        for key,item in value.items():
            name=path+'.'+key if path else key
            if isinstance(item,dict):walk(item,name);continue
            group=name.split('.')[0]
            effect='立即生效'
            if group=='model':effect='无会话时保存；已有会话需暂停并明确重置切换'
            if group in ('rotation','execution','media','transport'):effect='暂停且空闲后保存；受管 dsh 重新创建'
            if group=='transport':effect='暂停且空闲后保存；重建 dsh 与平台连接'
            if group=='recall':effect='下一安全边界'
            if group in ('napcat','bridge'):effect='保存后重建连接；在线状态另行核查'
            if group=='web':effect='重启本体后生效' if '.auth.' not in name else '后续认证请求生效'
            if name=='napcat.bot_id':effect='总览暂停空闲后统一保存；换身份确认，旧域只读、平台关闭'
            if name=='permissions.master_accounts':effect='总览统一保存；保留当前管理员，后续认证请求生效'
            result.append(dict(path=name,group='总览与控制' if name in ('enabled','napcat.bot_id','permissions.master_accounts') else LABELS.get(group,group),label=LABELS.get(key,key),default=item,type=type(item).__name__,range=RANGES.get(name),readonly=name in ('version','web.host','model.protocol'),effect=effect))
    walk(DEFAULT)
    return result
