"""受管 dsh 进程：相关 ID 分发、有限等待和独立 stderr 脱敏诊断。"""
import concurrent.futures
import json
import logging
import os
from pathlib import Path
import subprocess
import threading
import uuid


class DshManager:
    def __init__(self, node, config, root, domain_url, token, settle=None, *, catalog=None):
        self.settle, self.domain_token = settle, token
        self.config = json.loads(Path(config).read_text())
        from .cards import catalog_description, load_decks
        # Pass only catalog metadata, never card bodies. A file avoids environment
        # size limits for large catalogs; the child reads it once before registration.
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        deck_path = root / 'deck-tool-description.json'
        deck_path.write_text(json.dumps(catalog_description(
            catalog if catalog is not None else load_decks(Path(config).parent)),
            ensure_ascii=False), encoding='utf-8')
        directory = Path(__file__).resolve().parents[1] / 'agent_runtime'
        env = dict(os.environ, PW_CONFIG_PATH=str(config), PW_SESSION_ROOT=str(root),
                   PW_DECK_DESCRIPTION_PATH=str(deck_path.resolve()), PW_DOMAIN_URL=domain_url, PW_DOMAIN_TOKEN=token, DSH_HOME=str(root))
        # 启动前核对精确 Node、上游制品和产品 profile，不允许浮动升级。
        subprocess.run([node, 'scripts/setup-production.mjs'], cwd=directory, env=env,
                       check=True, timeout=30, stdout=subprocess.DEVNULL)
        self.lock, self.pending = threading.Lock(), {}
        self.process = subprocess.Popen([node, '--import', 'tsx', 'scripts/product-driver.ts'],
            cwd=directory, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.errors = threading.Thread(target=self._stderr, daemon=True)
        self.reader.start(); self.errors.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    logging.getLogger('PersonaWeaver').warning('dsh non-protocol stdout suppressed')
                    continue
                with self.lock:
                    future = self.pending.pop(value.get('id'), None)
                if future and not future.done():
                    if value.get('ok'):
                        future.set_result(value['result'])
                    else:
                        future.set_exception(RuntimeError(value.get('error', 'dsh_request_failed')))
        finally:
            with self.lock:
                pending, self.pending = self.pending, {}
            for future in pending.values():
                if not future.done():
                    future.set_exception(RuntimeError('dsh_exited'))

    def _stderr(self):
        # 上游错误可能包含 Provider URL/正文，只计数并保留固定错误类别。
        for line in self.process.stderr:
            if line.strip():
                logging.getLogger('PersonaWeaver').warning('dsh diagnostic emitted (content suppressed)')

    def request(self, method, timeout=None, **args):
        from .time_display import project
        if 'data' in args:args={**args,'data':project(args['data'])}
        execution=self.config.get('execution', {})
        phase='extract' if method in ('extract_stage','evolve') else 'summary' if method=='summarize' else 'chat' if method in ('prompt','continue','remind') else None
        if timeout is None:
            timeout=execution.get(phase+'_deadline_seconds',1800 if phase in ('extract','summary') else 600)+execution.get('cancel_grace_seconds',10) if phase else execution.get('rpc_timeout_seconds',30)
        ident = uuid.uuid4().hex
        future = concurrent.futures.Future()
        with self.lock:
            if self.process.poll() is not None:
                raise RuntimeError('dsh_exited')
            self.pending[ident] = future
            try:
                line=json.dumps(dict(version=1, id=ident, method=method, **args),ensure_ascii=False)
                if len(line.encode())>self.config.get('transport',{}).get('ipc_max_bytes',64*1024*1024):raise ValueError('ipc_request_bytes_exceeded')
                self.process.stdin.write(line + '\n')
                self.process.stdin.flush()
            except (OSError, ValueError):
                self.pending.pop(ident, None)
                raise
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            # 不能在子进程仍执行时释放本体scope所有权。先询问/取消，再等原RPC结算。
            if method not in ('cancel_request','request_status','shutdown'):
                try:
                    self.request('request_status',timeout=2,request_id=ident)
                    self.request('cancel_request',timeout=2,request_id=ident)
                    future.result(execution.get('cancel_grace_seconds',10))
                except Exception:
                    pass
            if not future.done() and self.process.poll() is None:
                self.process.kill()
                self.process.wait()  # 确认执行者退出；已发送工具的unknown账本仍禁止重发。
            raise TimeoutError('dsh_deadline_cancelled_or_process_exited')
        finally:
            with self.lock:
                self.pending.pop(ident, None)
            if phase and self.settle:
                self.settle(self.domain_token,args.get('session'),self.process.poll() is not None)

    def close(self):
        try:
            if self.process.poll() is None:
                try:
                    self.request('shutdown', timeout=5)
                except (RuntimeError, TimeoutError, OSError):
                    self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill(); self.process.wait()
        finally:
            for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                stream.close()
