"""宿主薄桥：有界入站重放、持久发送去重，不装配本体或保存原 event。"""
import asyncio
import html
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
import websockets


def segments(raw):
    result, offset = [], 0
    for match in re.finditer(r'\[(?:OP|CQ):([^,\]]+)([^\]]*)\]', str(raw)):
        if match.start() > offset:
            result.append({'type': 'text', 'data': {'text': html.unescape(str(raw)[offset:match.start()])}})
        typ = match[1]
        data = dict(item.split('=', 1) for item in match[2].lstrip(',').split(',') if '=' in item)
        data = {k: html.unescape(v) for k, v in data.items()}
        if typ == 'at':
            data = {'qq': data.get('id', data.get('qq', ''))}
        result.append({'type': typ, 'data': data}); offset = match.end()
    if offset < len(str(raw)):
        result.append({'type': 'text', 'data': {'text': html.unescape(str(raw)[offset:])}})
    return result


class ThinBridge:
    def __init__(self, bot, sender, url, token, ledger):
        self.bot, self.sender, self.url, self.token = str(bot), sender, url, token
        self.ledger = str(ledger)
        Path(ledger).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.ledger) as c:
            c.execute('CREATE TABLE IF NOT EXISTS sends(id TEXT PRIMARY KEY,payload TEXT NOT NULL,accepted INTEGER NOT NULL)')
        os.chmod(self.ledger, 0o600)
        self.lock, self.pending = threading.Lock(), {}
        self.policy = []
        self.stopped, self.socket, self.generation = threading.Event(), None, None
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=lambda: self.loop.run_until_complete(self.run()), daemon=True)
        self.thread.start()

    def enqueue(self, message):
        # 回调只复制 JSON；网络/LLM 不在宿主事件栈上等待。
        frozen = json.loads(json.dumps(message))
        key = frozen['message_id']
        with self.lock:
            if len(self.pending) >= 100 and key not in self.pending:
                logging.getLogger('PersonaWeaver.bridge').warning('bridge input capacity exhausted')
                return False
            self.pending[key] = frozen
        return True

    async def run(self):
        delay = .2
        while not self.stopped.is_set():
            try:
                async with websockets.connect(self.url, open_timeout=5, ping_interval=20, ping_timeout=10) as ws:
                    self.socket = ws
                    await ws.send(json.dumps({'version': 1, 'bot_id': self.bot, 'token': self.token}))
                    hello = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    if hello.get('version') != 1:
                        raise ValueError('bridge_version')
                    self.generation = hello['generation']; self.policy = hello.get('policy', []); delay = .2
                    sent = set()
                    while not self.stopped.is_set():
                        with self.lock:
                            queued = list(self.pending.items())
                        for ident, message in queued:
                            if ident not in sent:
                                await ws.send(json.dumps({'type': 'input', 'id': ident, 'generation': self.generation, 'message': message}))
                                sent.add(ident)
                        try:
                            raw = await asyncio.wait_for(ws.recv(), .2)
                        except TimeoutError:
                            continue
                        data = json.loads(raw)
                        if data.get('type') == 'policy' and data.get('generation') == self.generation:
                            self.policy = data.get('policy', [])
                        elif data.get('type') == 'ack':
                            with self.lock:
                                self.pending.pop(data['id'], None)
                            if data.get('error'):
                                logging.getLogger('PersonaWeaver.bridge').warning('core rejected bridge input')
                        elif data.get('type') == 'send':
                            if data.get('generation') != self.generation:
                                continue
                            accepted = await asyncio.to_thread(self.execute, data)
                            await ws.send(json.dumps({'type': 'receipt', 'id': data['id'], 'generation': self.generation, 'host_accepted': accepted}))
            except (OSError, ValueError, KeyError, websockets.exceptions.WebSocketException):
                logging.getLogger('PersonaWeaver.bridge').warning('bridge disconnected')
            finally:
                self.socket = None
            await asyncio.sleep(delay)
            delay = min(delay*2, 5)

    def execute(self, data):
        if data.get('generation') != self.generation or self.stopped.is_set():
            return False
        payload = json.dumps([data['scope_type'], data['scope_id'], data['text']]+([data['reply_to_message_id']] if data.get('reply_to_message_id') else []), ensure_ascii=False)
        with sqlite3.connect(self.ledger) as c:
            c.execute('BEGIN IMMEDIATE')
            prior = c.execute('SELECT payload,accepted FROM sends WHERE id=?', (data['id'],)).fetchone()
            if prior:
                return prior[0] == payload and bool(prior[1])
            c.execute('INSERT INTO sends VALUES(?,?,0)', (data['id'], payload))
        # 先落盘 unknown 再调用宿主；崩溃重启绝不重发。
        try:
            text=data['text']
            if data.get('reply_to_message_id'):
                ident=html.escape(str(data['reply_to_message_id']),quote=True).replace('[','&#91;').replace(']','&#93;').replace(',','&#44;')
                text='[OP:reply,id='+ident+']'+text
            self.sender(data['scope_type'], data['scope_id'], text)
        except Exception:
            logging.getLogger('PersonaWeaver.bridge').warning('host send failed or uncertain')
            return False
        with sqlite3.connect(self.ledger) as c:
            c.execute('UPDATE sends SET accepted=1 WHERE id=?', (data['id'],))
        return True

    def close(self):
        self.stopped.set()
        if self.socket and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.socket.close(), self.loop)
        self.thread.join(10)
        if not self.thread.is_alive():
            self.loop.close()


class OlivOSAdapter:
    def __init__(self):
        self.clients = {}

    def handle(self, event, group, proc, olivos):
        bot = str(event.bot_info.id)
        if bot not in self.clients:
            token = os.environ.get('PW_BRIDGE_TOKEN')
            if not token:
                return False
            # fake_sdk_event 只绑定 bot_info 与长期 Proc，不保存入站 event。
            capability = olivos.API.Event(olivos.contentAPI.fake_sdk_event(event.bot_info, fakename='PersonaWeaver'),
                                          log_func=lambda *args: None, Proc=proc)
            root = Path(os.environ.get('PW_BRIDGE_STATE', 'plugin/data/PersonaWeaverBridge'))
            safe_bot = uuid.uuid5(uuid.NAMESPACE_URL, bot).hex
            self.clients[bot] = ThinBridge(bot, lambda kind, target, text: capability.send(kind, target, text),
                os.environ.get('PW_BRIDGE_URL', 'ws://127.0.0.1:8766'), token, root/(safe_bot+'.sqlite'))
        data = event.data
        sender = str(data.user_id)
        if sender == bot:
            return False
        parts = segments(data.message)
        message = {'bot_id': bot, 'scope_type': 'group' if group else 'private',
                   'scope_id': str(data.group_id) if group else sender, 'sender_id': sender,
                   'sender_name': str(getattr(data, 'sender', {}).get('name', '')),
                   'message_id': str(getattr(data, 'message_id', None) or 'generated-'+uuid.uuid4().hex),
                   'timestamp': datetime.now(timezone.utc).isoformat(),
                   'segments': parts, 'mentions': [x['data']['qq'] for x in parts if x['type']=='at'],
                   'reply_to': next((x['data'].get('id') for x in parts if x['type']=='reply'), None),
                   'text': ''.join(x['data']['text'] for x in parts if x['type']=='text')}
        accepted = self.clients[bot].enqueue(message)
        # 仅隐私说明是明确消费入口；普通观察一律不阻断其他插件。
        client = self.clients[bot]
        permitted = client.socket is not None and any(p['scope_type'] == message['scope_type'] and p['scope_id'] == message['scope_id'] and not p['silent'] for p in client.policy)
        if accepted and permitted and message['text'].strip() == '.ai privacy':
            event.set_block()
        return accepted

    def close(self):
        for client in self.clients.values():
            client.close()
        self.clients.clear()
