"""单连接收事件/echo 回执；断线与超时的发送保持 unknown，不重发。"""
import asyncio
import json
import logging
import uuid
import sqlite3
from datetime import datetime, timezone
import websockets


def normalize(event):
    if event.get('post_type') != 'message' or event.get('message_type') not in ('group', 'private'):
        return None
    bot, sender = str(event['self_id']), str(event['user_id'])
    if sender == bot:
        return None
    segments = event.get('message')
    if not isinstance(segments, list):
        raise ValueError('onebot_array_required')
    kind = event['message_type']
    result = {'bot_id': bot, 'scope_type': kind,
              'scope_id': str(event['group_id'] if kind == 'group' else sender),
              'sender_id': sender, 'sender_name': event.get('sender', {}).get('card') or event.get('sender', {}).get('nickname', ''),
              'message_id': str(event.get('message_id') or 'generated-' + uuid.uuid4().hex),
              'timestamp': datetime.fromtimestamp(event.get('time', 0), timezone.utc).isoformat(),
              'segments': [], 'mentions': [], 'reply_to': None, 'text': ''}
    for segment in segments:
        typ, data = segment.get('type', 'unknown'), segment.get('data', {})
        if not isinstance(data, dict):
            raise ValueError('invalid_segment')
        item = {'type': typ, 'data': data}
        result['segments'].append(item)
        if typ == 'text':
            result['text'] += str(data.get('text', ''))
        elif typ == 'at':
            result['mentions'].append(str(data.get('qq', '')))
        elif typ == 'reply':
            result['reply_to'] = str(data.get('id', ''))
    return result


class NapCatClient:
    def __init__(self, config, token, accept, max_size=64*1024*1024):
        self.max_size=max_size
        self.config, self.token, self.accept = config, token, accept
        self.socket = None
        self.pending = {}
        self.stopped = asyncio.Event()
        self.stats = {'online': False, 'reconnects': 0, 'errors': 0, 'rejected': 0}
        self.queue = asyncio.Queue(100)

    async def run(self):
        worker = asyncio.create_task(self._ingress())
        delay = .2
        try:
            while not self.stopped.is_set():
                try:
                    headers = {'Authorization': 'Bearer ' + self.token} if self.token else {}
                    async with websockets.connect(self.config['url'], additional_headers=headers, open_timeout=5,
                                                  ping_interval=20, ping_timeout=10, max_size=self.max_size, max_queue=32) as ws:
                        # close 可能发生在握手等待中；成功返回后必须再次检查，避免挂住停机。
                        if self.stopped.is_set():
                            return
                        self.socket = ws; self.stats['online'] = True; delay = .2
                        async for raw in ws:
                            data = json.loads(raw)
                            echo = data.get('echo')
                            if echo in self.pending:
                                future = self.pending.pop(echo)
                                if not future.done():
                                    payload = data.get('data') or {}
                                    if data.get('status') == 'ok' and data.get('retcode') == 0 and payload.get('message_id') is not None:
                                        future.set_result({'status': 'confirmed', 'message_id': str(payload['message_id'])})
                                    elif data.get('status') == 'failed' or data.get('retcode', 0) != 0:
                                        future.set_result({'status': 'failed'})
                                    else:
                                        future.set_result({'status': 'unknown'})
                                continue
                            message = normalize(data)
                            if message:
                                if message['bot_id'] != self.config['bot_id']:
                                    self.stats['rejected'] += 1
                                    continue
                                try:
                                    self.queue.put_nowait(message)
                                except asyncio.QueueFull:
                                    self.stats['rejected'] += 1
                except (OSError, ValueError, KeyError, TypeError, OverflowError, websockets.exceptions.WebSocketException):
                    self.stats['errors'] += 1
                finally:
                    self.socket = None; self.stats['online'] = False
                    for future in self.pending.values():
                        if not future.done():
                            future.set_result({'status': 'unknown'})
                    self.pending.clear()
                if not self.stopped.is_set():
                    self.stats['reconnects'] += 1
                    try:
                        await asyncio.wait_for(self.stopped.wait(), delay)
                    except TimeoutError:
                        pass
                    delay = min(delay*2, 10)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def _ingress(self):
        while True:
            message = await self.queue.get()
            try:
                await asyncio.to_thread(self.accept, message, 'napcat')
            except (PermissionError, ValueError, OSError, sqlite3.Error):
                self.stats['rejected'] += 1
                logging.getLogger('PersonaWeaver').warning('NapCat input not accepted')
            finally:
                self.queue.task_done()

    async def send(self, scope, args, operation):
        if not self.socket or scope['bot_id'] != self.config['bot_id']:
            return {'status': 'failed'}
        if len(self.pending) >= 100:
            return {'status': 'failed'}
        echo = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[echo] = future
        kind = scope['scope_type']
        segments = []
        if args.get('reply_to_message_id'):
            segments.append({'type': 'reply', 'data': {'id': args['reply_to_message_id']}})
        segments.append({'type': 'text', 'data': {'text': args['text']}})
        try:
            await self.socket.send(json.dumps({'action': 'send_group_msg' if kind == 'group' else 'send_private_msg',
                'params': {'group_id' if kind == 'group' else 'user_id': scope['scope_id'], 'message': segments}, 'echo': echo}))
            return await asyncio.wait_for(future, 10)
        except (OSError, TimeoutError, websockets.exceptions.WebSocketException):
            return {'status': 'unknown'}
        finally:
            self.pending.pop(echo, None)

    async def close(self):
        self.stopped.set()
        if self.socket:
            await self.socket.close()
