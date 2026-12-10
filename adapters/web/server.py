"""标准库 HTTP + 固定 worker/有界 socket 队列；仅 loopback。"""
import ipaddress
import json
import queue
import re
import socket
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from .auth import AuthError
from .routes import dispatch
from ...personaweaver.storage import Conflict as ConfigConflict

# 静态资源闭集由 Handler 精确匹配；路径不在此集合即拒绝，不能任意读取磁盘。
STATIC=frozenset(('index.html','styles.css','api.js','app.js','p5.js','scope-ui.js','history-ui.js','request-ui.js','request-card.js','request-render.js','assets-ui.js','time-display.js'))


def unique_object(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise ValueError('duplicate_json_field')
        value[key]=item
    return value


# 返回 Host 是否为允许的回环名称及可选合法端口；不解析任意域名。
def local_authority(host):
    """浏览器本地转发可改变端口；仅接受固定回环名称，拒绝任意代理域名。"""
    match=re.fullmatch(r'(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?',host,re.IGNORECASE)
    return bool(match and (match[2] is None or 1 <= int(match[2]) <= 65535))


# 由 Runtime 管理的本地管理服务；主监听线程分发 socket，固定 worker 执行 Handler。
class WebServer(HTTPServer):
    # 验证监听 IP 是回环，建立有界队列并绑定端口；线程到 start 才运行。
    def __init__(self,service,auth,config):
        if not ipaddress.ip_address(config['host']).is_loopback:raise ValueError('loopback required')
        self.service,self.auth,self.config=service,auth,config
        self.address_family=socket.AF_INET6 if ':' in config['host'] else socket.AF_INET
        self.queue=queue.Queue(config['queue_capacity']);self.stopped=threading.Event();self.started=False
        super().__init__((config['host'],config['port']),Handler)
        self.workers=[threading.Thread(target=self._work,name=f'PersonaWeaver-http-{i}',daemon=True) for i in range(config['worker_count'])]
        self.thread=threading.Thread(target=self.serve_forever,kwargs={'poll_interval':0.2},name='PersonaWeaver-http',daemon=True)
    # 首次调用启动 worker 与 serve_forever，后续调用直接返回。
    def start(self):
        if self.started:return
        self.started=True
        for worker in self.workers:worker.start()
        self.thread.start()
    # 给客户端设置有限超时后无等待入队；队列满直接回 503 并关闭该 socket。
    def process_request(self,request,address):
        request.settimeout(self.config['request_timeout_seconds'])
        try:self.queue.put_nowait((request,address))
        except queue.Full:
            try:request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            finally:self.shutdown_request(request)
    # 持续取队列直到停止且队列耗尽；停止后的排队连接只关闭，不再调用 Handler。
    def _work(self):
        while not self.stopped.is_set() or not self.queue.empty():
            try:request,address=self.queue.get(timeout=.2)
            except queue.Empty:continue
            try:
                if not self.stopped.is_set():self.finish_request(request,address)
            except (OSError,ValueError):pass  # 断开的本地客户端不影响后续请求。
            # 每个已取出的连接无论处理成功或异常都关闭并归还队列计数。
            finally:self.shutdown_request(request);self.queue.task_done()
    # 设置停止、关闭监听；可选有限等待非当前工作线程，重复停止不会重复关闭监听。
    def shutdown(self,wait=True):
        if not self.stopped.is_set():
            self.stopped.set()
            if self.started:super().shutdown()
            self.server_close()
        if not wait:return
        for worker in self.workers:
            if worker.ident is not None and worker is not threading.current_thread():worker.join(timeout=self.config['request_timeout_seconds']+1)
        if self.thread.ident is not None and self.thread is not threading.current_thread():self.thread.join(timeout=1)


# HTTP 边界负责 Host/Origin、JSON 限额、Cookie/CSRF 与异常状态映射，业务交 routes.dispatch。
class Handler(BaseHTTPRequestHandler):
    server_version='PersonaWeaver'
    # 覆盖标准访问日志回调，不记录请求参数。
    def log_message(self,*args):pass  # 请求 URL/口令/正文不能进入普通 HTTP 日志。
    # 标准库 GET 回调转入统一路由。
    def do_GET(self):self.handle_route('GET')
    # 标准库 POST 回调转入统一路由并走写请求检查。
    def do_POST(self):self.handle_route('POST')
    # 标准库 PUT 回调转入统一路由并走写请求检查。
    def do_PUT(self):self.handle_route('PUT')
    # 将 bytes 直出或对象 JSON 编码；写长度、安全头与可选 Cookie/下载头，再输出响应体。
    def send(self,status,value,headers=None,content_type='application/json; charset=utf-8'):
        if isinstance(value,dict) and self.headers.get('X-PW-Display-Time')=='1':
            from ...personaweaver.time_display import display_catalog
            value={**value,'_pw_time_display':display_catalog(value)}
        data=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status)
        for k,v in {'Content-Type':content_type,'Content-Length':str(len(data)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                    'Content-Security-Policy':"default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'",'Referrer-Policy':'no-referrer',**(headers or {})}.items():self.send_header(k,v)
        self.end_headers();self.wfile.write(data)
    # 处理当前请求；先验证 Host，静态文件可匿名读取，API 登录之外需会话认证。
    def handle_route(self,method):
        try:
            host=self.headers.get('Host','')
            if len(self.headers.get_all('Host',[]))!=1 or not local_authority(host):
                return self.send(403,{'error':'invalid_host'})
            path=urlsplit(self.path).path
            # 根路径固定映射 index.html；只读 STATIC 内文件，按扩展名选择内容类型。
            if method=='GET' and not path.startswith('/api/'):
                name='index.html' if path=='/' else path.lstrip('/')
                if name not in STATIC:return self.send(404,{'error':'not_found'})
                data=(Path(__file__).parent/'static'/name).read_bytes()
                mime='text/html' if name.endswith('.html') else 'text/css' if name.endswith('.css') else 'text/javascript'
                return self.send(200,data,content_type=mime+'; charset=utf-8')
            body={}
            # 写请求要求同源 JSON 且不接受 Transfer-Encoding；按 Content-Length 限额读取对象。
            if method!='GET':
                # Origin 与浏览器访问的 authority 匹配，而不是隧道另一端的监听地址。
                if len(self.headers.get_all('Origin',[]))!=1 or self.headers.get('Origin')!='http://'+host:
                    return self.send(403,{'error':'invalid_origin'})
                if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send(415,{'error':'application_json_required'})
                if self.headers.get('Transfer-Encoding'):return self.send(400,{'error':'unsupported_transfer_encoding'})
                length=int(self.headers.get('Content-Length','0'))
                if length<0 or length>self.server.config['max_body_bytes']:return self.send(413,{'error':'body_too_large'})
                body=json.loads(self.rfile.read(length) or b'{}',object_pairs_hook=unique_object)
                if not isinstance(body,dict):raise ValueError('object_required')
            # 登录以来源地址参与限流，设置 HttpOnly/SameSite Cookie，并将 CSRF 返回前端内存。
            if path=='/api/auth/login' and method=='POST':
                token,csrf,actor=self.server.auth.login(body.get('username'),body.get('password'),self.client_address[0])
                return self.send(200,{'actor':actor,'csrf':csrf},{'Set-Cookie':f'pw_session={token}; Path=/; HttpOnly; SameSite=Strict'})
            # 除登录外提取 pw_session；写请求将 X-CSRF-Token 传给 AuthService.authenticate。
            cookie=SimpleCookie(self.headers.get('Cookie',''))
            token=cookie['pw_session'].value if 'pw_session' in cookie else ''
            actor=self.server.auth.authenticate(token,self.headers.get('X-CSRF-Token','') if method!='GET' else None)
            # 先删除服务端会话再清除浏览器 Cookie。
            if path=='/api/auth/logout' and method=='POST':
                self.server.auth.logout(token)
                return self.send(200,{'logged_out':True},{'Set-Cookie':'pw_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'})
            status,value=dispatch(self.server.service,self.server.auth,method,self.path,actor,body,self.headers)
            self.send(status,value)
        # 业务异常分别转 409/401/403/404/422；I/O 超时关闭连接，未知异常记录堆栈后回通用 500。
        except ConfigConflict:self.send(409,{'error':'configuration_conflict'})
        except AuthError as error:self.send(401,{'error':str(error)})
        except PermissionError:self.send(403,{'error':'forbidden'})
        except FileNotFoundError:self.send(404,{'error':'not_found'})
        except (ValueError,KeyError,TypeError) as error:self.send(422,{'error':str(error)[:200]})
        except (OSError,TimeoutError):self.close_connection=True
        except Exception:
            import logging
            logging.getLogger('PersonaWeaver.web').exception('管理请求失败')
            self.send(500,{'error':'internal_error'})
