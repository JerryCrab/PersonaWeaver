"""P0 宿主/OneBot 合同原型；没有网络连接入口或真实 QQ 发送。"""
from dataclasses import dataclass, field


def scope(bot, group):
    return f'qq:{bot}:group:{group}'


def onebot_message(event):
    if event.get('post_type') != 'message' or event.get('message_type') != 'group':
        raise ValueError('unsupported_event')
    if str(event['user_id']) == str(event['self_id']):
        return None  # 自身回传不会再次唤醒模型。
    segments = event['message']
    if not isinstance(segments, list):
        raise ValueError('array_segments_required')
    return {'scope': scope(event['self_id'], event['group_id']), 'bot': str(event['self_id']),
            'message_id': str(event['message_id']), 'sender': str(event['user_id']),
            'timestamp': event['time'], 'segments': segments,
            'ingress_id': f"qq:{event['self_id']}:{event['group_id']}:{event['message_id']}"}


@dataclass
class HostBridge:
    """长寿命 bot 发送能力；事件对象不得跨 IPC，重连使旧执行代次失效。"""
    bots: dict
    generation: int = 0
    deliveries: dict = field(default_factory=dict)
    incoming: set = field(default_factory=set)

    def handshake(self, version, authenticated):
        if version != 1 or not authenticated:
            raise PermissionError('handshake_rejected')
        self.generation += 1
        return {'version': 1, 'generation': self.generation, 'capabilities': ['host_accepted'], 'bots': list(self.bots)}

    def accept(self, event):
        key = event['ingress_id']
        duplicate = key in self.incoming
        self.incoming.add(key)
        return {'accepted': True, 'duplicate': duplicate, 'block': False}

    def send(self, delivery_id, bot, group, text, generation):
        if generation != self.generation or bot not in self.bots:
            raise PermissionError('stale_connection_or_bot')
        payload = (bot, group, text)
        if delivery_id in self.deliveries:
            previous, result = self.deliveries[delivery_id]
            if previous != payload:
                raise ValueError('delivery_conflict')
            return result
        # 先登记 unknown。调用抛错或发送后崩溃都不能自动再发一次。
        result = {'status': 'unknown', 'host_accepted': False, 'delivery_id': delivery_id}
        self.deliveries[delivery_id] = (payload, result)
        self.bots[bot](group, text)
        result['host_accepted'] = True
        return result


class OneBotReplies:
    """echo 只关联请求，不代表平台发送幂等。"""
    def __init__(self):
        self.pending = {}

    def request(self, echo, group, text):
        if echo in self.pending:
            raise ValueError('duplicate_echo')
        self.pending[echo] = {'status': 'unknown'}
        return {'action': 'send_group_msg', 'params': {'group_id': group, 'message': [{'type': 'text', 'data': {'text': text}}]}, 'echo': echo}

    def response(self, data):
        echo = data.get('echo')
        if echo not in self.pending:
            raise ValueError('unknown_echo')
        payload = data.get('data') if isinstance(data.get('data'), dict) else {}
        if data.get('status') == 'ok' and data.get('retcode') == 0 and payload.get('message_id') is not None:
            result = {'status': 'confirmed', 'message_id': str(data['data']['message_id'])}
        elif data.get('status') == 'failed' or data.get('retcode', 0) != 0:
            result = {'status': 'failed'}
        else:
            result = {'status': 'unknown'}
        self.pending[echo] = result
        return result


def olivos_bot_sender(olivos, bot_info, proc=None):
    """宿主内构造 bot 能力，使用公开 fake SDK，不依赖最近一条入站 event。"""
    event = olivos.API.Event(olivos.contentAPI.fake_sdk_event(bot_info, fakename='PersonaWeaver-P0'),
                            log_func=lambda *args: None, Proc=proc)
    def send(group, text):
        # API.send 丢弃底层返回；上层必须维持 unknown，不能伪造 confirmed。
        event.send('group', group, text)
    return send
