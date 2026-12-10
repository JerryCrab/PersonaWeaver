"""仅本机受鉴权的 dsh→领域工具 IPC，不接受调用者自报 scope/role。"""
from .write_errors import WriteDenied
import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import secrets
from collections import Counter


class DomainServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, call, token):
        self.call, self.token = call, token
        self.condition=threading.Condition()
        self.executing=Counter()
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def dispatch(self, token, request):
        key=(token,request['session'])
        with self.condition:
            if not hmac.compare_digest(token,self.token):raise PermissionError('expired_process_token')
            self.executing[key]+=1
        try:
            return self.call(request['session'],request['method'],request['args'],request['operation_id'])
        finally:
            with self.condition:
                self.executing[key]-=1
                if not self.executing[key]:del self.executing[key]
                self.condition.notify_all()

    def settle(self, token, session, process_exited):
        # 模型取消不能撤销已进入本体的工具。执行者确认退出后撤销其token，
        # 再等这些领域调用结算；不让迟到HTTP在下一次重试中重新获得权限。
        with self.condition:
            if process_exited and self.token==token:self.token=secrets.token_urlsafe(32)
            self.condition.wait_for(lambda:not any(n for (owner,scope),n in self.executing.items() if owner==token and (process_exited or scope==session)))

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server_port}/domain'

    def close(self):
        self.shutdown(); self.server_close(); self.thread.join(2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(25)
        status, value = 200, {}
        request = {}
        try:
            if self.path != '/domain' or not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token):
                raise PermissionError('authentication')
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 1024*1024 or self.headers.get('Transfer-Encoding'):
                raise ValueError('body_size')
            request = json.loads(self.rfile.read(size))
            if request.get('version') != 1:
                raise ValueError('version')
            result = self.server.dispatch(self.headers.get('Authorization','')[7:],request)
            # Display projection only for model tools, not coordinator state/digests.
            if request.get('method') in ('read_memory','request_memory_update','apply_event_memory','apply_profile_memory','apply_knowledge_memory','complete_memory_stage'):
                from .time_display import project
                result=project(result)
            value = {'ok': True, 'result': result}
        except WriteDenied as error:
            status,value=403,{'ok':False,'error':str(error),'detail':error.detail}
        except PermissionError:
            status, value = 403, {'ok': False, 'error': 'forbidden'}
        except (KeyError, ValueError, TypeError) as error:
            from .write_errors import public_error
            if request.get('method') in ('apply_event_memory','apply_profile_memory','apply_knowledge_memory','complete_memory_stage','read_memory','draw_cards'):
                code, recovery = public_error(str(error))
                detail={'code':code,'next_step':recovery}
                if getattr(error,'failure_id',None):detail['failure_id']=error.failure_id
                if getattr(error,'failure_ids',None):detail['failure_ids']=error.failure_ids
                status, value = 422, {'ok':False,'error':code,'detail':detail}
            else:
                status, value = 422, {'ok': False, 'error': 'invalid_operation'}
        except Exception:
            status, value = 500, {'ok': False, 'error': 'domain_failure'}
        data = json.dumps(value).encode()
        try:
            self.send_response(status); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):
            # 对端退出不撤回已经提交的事务；凭 operation ID 查询结果。
            pass
