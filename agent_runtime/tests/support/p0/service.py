"""P0 隔离领域服务：只允许 mock 发送与模拟记忆，绝不打开产品业务库。"""
import hmac
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4


class DomainService:
    """服务端持有授权绑定；工具参数不能选择 scope、角色或 generation。"""
    def __init__(self, path=':memory:'):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, request TEXT, result TEXT)')
        self.bindings = {}
        self.generations = {}
        self.memory = {}
        self.sent = []
        self.lock = threading.RLock()

    def bind(self, session, scope, role='main', phase=None, policy='auto', generation=1):
        if role not in ('main', 'extract') or policy not in ('auto', 'require', 'forbid'):
            raise ValueError('invalid_binding')
        with self.lock:
            self.bindings[session] = dict(scope=scope, role=role, phase=phase, policy=policy, generation=generation)
            self.generations.setdefault(scope, generation)

    def call(self, req):
        with self.lock:
            if not isinstance(req, dict) or not isinstance(req.get('args', {}), dict):
                raise ValueError('request_shape')
            if req.get('version') != 1:
                raise ValueError('protocol_version')
            b = self.bindings.get(req.get('session'))
            if not b or b['generation'] != self.generations[b['scope']]:
                raise PermissionError('stale_or_unbound')
            method, args = req['method'], req.get('args', {})
            if method == 'send_group_message' and (b['role'] != 'main' or b['policy'] == 'forbid'):
                raise PermissionError('send_denied')
            if method == 'request_memory_update' and b['role'] != 'main':
                raise PermissionError('job_denied')
            if method == 'apply_memory' and (b['role'] != 'extract' or args.get('kind') != b['phase']):
                raise PermissionError('write_denied')
            if method not in ('read_memory', 'send_group_message', 'request_memory_update', 'apply_memory'):
                raise ValueError('unknown_method')
            op = req['operation_id']
            fingerprint = json.dumps(req, sort_keys=True)
            row = self.db.execute('SELECT request,result FROM operations WHERE id=?', (op,)).fetchone()
            if row:
                if row[0] != fingerprint:
                    raise ValueError('operation_conflict')
                return json.loads(row[1])
            scope = b['scope']
            if method == 'read_memory':
                result = {'memories': self.memory.get(scope, [])}
            elif method == 'send_group_message':
                if set(args) != {'text'} or not isinstance(args['text'], str) or not 0 < len(args['text']) <= 2000:
                    raise ValueError('invalid_send')
                # P0 mock：平台确认只来自模拟适配器，不把 assistant 文本变成发送。
                result = {'status': 'confirmed', 'delivery_id': op, 'message_id': 'mock-' + str(len(self.sent) + 1)}
                self.sent.append({'scope': scope, 'text': args['text'], **result})
            elif method == 'request_memory_update':
                if set(args) != {'kind', 'instruction'} or args['kind'] not in ('person', 'knowledge') or not isinstance(args['instruction'], str):
                    raise ValueError('invalid_job')
                result = {'status': 'accepted', 'job_id': str(uuid4())}
            else:
                if set(args) != {'kind', 'expected_revision', 'text'} or not isinstance(args['text'], str) or len(args['text']) > 4000:
                    raise ValueError('invalid_memory')
                memories = self.memory.setdefault(scope, [])
                old = next((m for m in memories if m['kind'] == args['kind']), None)
                revision = old['revision'] if old else 0
                if args['expected_revision'] != revision:
                    raise ValueError('revision_conflict')
                if old:
                    memories.remove(old)
                record = {'id': args['kind'], 'kind': args['kind'], 'revision': revision + 1, 'text': args['text']}
                memories.append(record)
                result = {'status': 'committed', 'revision': revision + 1}
            self.db.execute('INSERT INTO operations VALUES (?,?,?)', (op, fingerprint, json.dumps(result)))
            self.db.commit()
            return result


class DomainServer:
    """本机、有界请求、显式 token 的 P0 IPC；不暴露绑定管理给模型。"""
    def __init__(self, service, token):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                if self.path != '/v1/domain' or not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token):
                    self.send_error(403)
                    return
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 < size <= 65536:
                        raise ValueError('request_size')
                    result = service.call(json.loads(self.rfile.read(size)))
                    body = {'ok': True, 'result': result}
                except (ValueError, KeyError, TypeError, PermissionError) as exc:
                    body = {'ok': False, 'error': type(exc).__name__}
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1/domain'
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
