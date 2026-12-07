"""本地 scrypt 认证、两级限流和每次请求的主控复核。"""
import hashlib
import hmac
import secrets
import threading
from datetime import datetime,timedelta,timezone


# 认证失败统一用 PermissionError 子类；server.Handler 映射为 401。
class AuthError(PermissionError):pass


# 会话令牌/CSRF 的单向摘要；数据库不保存浏览器持有的明文令牌。
def digest(text):return hashlib.sha256(text.encode()).hexdigest()
# 将口令与十六进制盐用固定参数 scrypt 派生为十六进制摘要，供 CLI 建户和 login 校验。
def password_hash(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1,dklen=32).hex()


# 由 Runtime 注入 AdminRepository 和动态配置读取器；HTTP Handler 调用登录、认证、注销。
class AuthService:
    # 建立进程内限流状态与锁，预计算虚拟账号摘要；可注入时钟以离线测试超时。
    def __init__(self,repository,config_provider,now=None):
        self.repo,self.config_provider=repository,config_provider
        self.now=now or (lambda:datetime.now(timezone.utc))
        self.revisions={}
        self.failures={};self.lock=threading.Lock()
        self.dummy_salt='00'*16
        self.dummy_hash=password_hash('invalid-account-placeholder',self.dummy_salt)

    # 输入账号/口令/来源 IP，成功创建数据库会话并返回 token、csrf、actor，失败抛 AuthError。
    def login(self,username,password,source):
        cfg=self.config_provider()['web']['auth'];now=self.now()
        if not isinstance(username,str) or not isinstance(password,str) or len(username)>100 or len(password)>1024:raise AuthError('登录失败')
        # 同时按账号和来源限制失败；密码修订变化可清除当前两个计数键。
        keys=('account:'+username,'source:'+source)
        account=self.repo.account(username)
        with self.lock:
            revision=account['password_revision'] if account else 0
            if username in self.revisions and self.revisions[username]!=revision:
                for key in keys:self.failures.pop(key,None)
            if len(self.revisions)<4096:self.revisions[username]=revision
            self.failures={k:v for k,v in self.failures.items() if v[1]>now}
            if any(self.failures.get(k,(0,now))[0]>=cfg['max_failures'] for k in keys):raise AuthError('登录失败，请稍后重试')
            if len(self.failures)>4096:raise AuthError('登录暂不可用')
        # 账号不存在仍执行 scrypt 和恒时摘要比较；耗时计算在限流锁外执行。
        expected=account['password_hash'] if account else self.dummy_hash
        actual=password_hash(password,account['salt'] if account else self.dummy_salt)
        valid=hmac.compare_digest(expected,actual)
        masters=self.config_provider()['permissions']['master_accounts']
        # 密码、启用状态和当前主控名单共同决定有效性；失败更新两类计数与封锁到期时间。
        if not valid or not account or not account['enabled'] or account['master_account'] not in masters:
            with self.lock:
                for key in keys:self.failures[key]=(self.failures.get(key,(0,now))[0]+1,now+timedelta(seconds=cfg['lockout_seconds']))
            raise AuthError('登录失败')
        with self.lock:
            for key in keys:self.failures.pop(key,None)
        # 随机生成双令牌，只把摘要和口令修订写 create_session；明文仅在返回值交给 HTTP 层。
        token,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        self.repo.create_session(digest(token),username,digest(csrf),now.isoformat(),(now+timedelta(seconds=cfg['absolute_timeout_seconds'])).isoformat(),account['password_revision'])
        return token,csrf,{'username':username,'master_account':account['master_account']}

    # 每次请求查会话与账号，复核主控、修订、绝对/空闲到期；成功续 last_seen_at 并返回 actor。
    def authenticate(self,token,csrf=None):
        hashed=digest(token);session=self.repo.session(hashed);now=self.now()
        config=self.config_provider();cfg=config['web']['auth']
        account=self.repo.account(session['username']) if session else None
        if not session or not account or not account['enabled'] or account['master_account'] not in config['permissions']['master_accounts'] or session['password_revision']!=account['password_revision'] or now>=datetime.fromisoformat(session['expires_at']) or now>=datetime.fromisoformat(session['last_seen_at'])+timedelta(seconds=cfg['idle_timeout_seconds']):
            self.repo.logout(hashed);raise AuthError('登录已过期')
        # GET 调用不传 csrf；写请求必须匹配会话 CSRF 摘要，失败不会续期。
        if csrf is not None and not hmac.compare_digest(digest(csrf),session['csrf_hash']):raise AuthError('CSRF 校验失败')
        self.repo.touch(hashed,now.isoformat())
        return {'username':account['username'],'master_account':account['master_account'],'expires_at':session['expires_at']}

    # 将客户端令牌摘要后交给 AdminRepository.logout 删除会话。
    def logout(self,token):self.repo.logout(digest(token))
