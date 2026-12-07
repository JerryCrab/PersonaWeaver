"""独立本体侧宿主桥接：鉴权、bot 绑定、连接代次与回执。"""
import asyncio
import hmac
import json
import secrets
import sqlite3
import websockets


class HostServer:
    def __init__(self, port, token, accept, policy=lambda bot: [], max_size=64*1024*1024):
        if not token:
            raise ValueError('bridge_token_required')
        self.port, self.token, self.accept, self.policy = port, token, accept, policy
        self.connections, self.pending = {}, {}
        self.server = None
        self.max_size = max_size

    async def start(self):
        self.server = await websockets.serve(self._connection, '127.0.0.1', self.port,
            max_size=self.max_size, max_queue=32, ping_interval=20, ping_timeout=10)
        self.port = self.server.sockets[0].getsockname()[1]

    async def _connection(self, ws):
        bot = generation = None
        admissions = set()
        last_admission = None
        try:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if hello.get('version') != 1 or not hmac.compare_digest(str(hello.get('token', '')), self.token):
                await ws.close(1008, 'authentication'); return
            bot = str(hello['bot_id'])
            generation = secrets.token_hex(16)
            old = self.connections.get(bot)
            self.connections[bot] = (generation, ws)
            if old:
                await old[1].close(1008, 'superseded')
            await ws.send(json.dumps({'type': 'hello', 'version': 1, 'generation': generation, 'capabilities': ['host_accepted'], 'policy': self.policy(bot)}))
            async for raw in ws:
                data = json.loads(raw)
                if self.connections.get(bot) != (generation, ws) or data.get('generation') != generation:
                    await ws.close(1008, 'stale_generation'); break
                if data.get('type') == 'input':
                    message = data['message']
                    if message.get('bot_id') != bot:
                        raise PermissionError('bot_binding')
                    if len(admissions) >= 32:
                        await ws.send(json.dumps({'type': 'ack', 'id': data['id'], 'error': 'capacity'}))
                        continue
                    async def admit(message=message, ident=data['id'], previous=last_admission):
                        if previous:
                            await previous
                        try:
                            if self.connections.get(bot) != (generation, ws):
                                raise PermissionError('stale_connection')
                            result = await asyncio.to_thread(self.accept, message, 'olivos')
                            ack = {'type': 'ack', 'id': ident, 'result': result}
                        except (ValueError, PermissionError, OSError, sqlite3.Error):
                            ack = {'type': 'ack', 'id': ident, 'error': 'not_accepted'}
                        try:
                            await ws.send(json.dumps(ack))
                        except websockets.exceptions.WebSocketException:
                            pass
                    task = asyncio.create_task(admit())
                    last_admission = task
                    admissions.add(task)
                    task.add_done_callback(admissions.discard)
                elif data.get('type') == 'receipt':
                    key = (bot, generation, data.get('id'))
                    future = self.pending.get(key)
                    if future and not future.done():
                        # 目前 OlivOS 公共 send 只有宿主入队，不能升级为平台确认。
                        future.set_result({'status': 'unknown', 'host_accepted': bool(data.get('host_accepted'))})
        except (TimeoutError, ValueError, KeyError, TypeError, PermissionError, websockets.exceptions.WebSocketException):
            pass
        finally:
            if admissions:
                await asyncio.gather(*admissions, return_exceptions=True)
            if bot and self.connections.get(bot) == (generation, ws):
                self.connections.pop(bot, None)
            for key, future in list(self.pending.items()):
                if key[:2] == (bot, generation) and not future.done():
                    future.set_result({'status': 'unknown'})

    async def send(self, scope, args, operation):
        connection = self.connections.get(scope['bot_id'])
        if not connection:
            return {'status': 'failed'}
        generation, ws = connection
        key = (scope['bot_id'], generation, operation)
        if len(self.pending) >= 100:
            return {'status': 'failed'}
        future = asyncio.get_running_loop().create_future()
        self.pending[key] = future
        try:
            await ws.send(json.dumps({'type': 'send', 'version': 1, 'generation': generation, 'id': operation,
                                      'scope_type': scope['scope_type'], 'scope_id': scope['scope_id'], 'text': args['text'],
                                      **({'reply_to_message_id':args['reply_to_message_id']} if args.get('reply_to_message_id') else {})}))
            return await asyncio.wait_for(future, 10)
        except (TimeoutError, OSError, websockets.exceptions.WebSocketException):
            return {'status': 'unknown'}
        finally:
            self.pending.pop(key, None)

    async def refresh_policy(self):
        for bot, (generation, ws) in list(self.connections.items()):
            try:
                await ws.send(json.dumps({'type': 'policy', 'generation': generation, 'policy': self.policy(bot)}))
            except websockets.exceptions.WebSocketException:
                continue

    async def close(self):
        if self.server:
            self.server.close(); await self.server.wait_closed()
