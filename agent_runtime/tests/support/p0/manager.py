"""P0 独立进程所有权示例；只管理自身启动的 dsh profile，不附着现有 Web。"""
import json
import os
from pathlib import Path
import selectors
import subprocess


class RuntimeManager:
    """有期限的 JSONL 管理客户端，停机只作用于当前子进程。"""
    def __init__(self, node, domain_url, token, root):
        directory = Path(__file__).parent
        env = dict(os.environ, PW_DOMAIN_URL=domain_url, PW_DOMAIN_TOKEN=token, PW_SESSION_ROOT=str(root), DSH_HOME=str(root))
        self.process = subprocess.Popen([node, '--import', 'tsx', 'scripts/driver.ts'], cwd=directory,
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.counter = 0

    def request(self, method, **args):
        if self.process.poll() is not None:
            raise RuntimeError('managed_runtime_exited')
        self.counter += 1
        self.process.stdin.write(json.dumps(dict(version=1, id=self.counter, method=method, **args)) + '\n')
        self.process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            if not selector.select(20):
                raise TimeoutError('management_deadline')
        response = json.loads(self.process.stdout.readline())
        if response.get('id') != self.counter or not response.get('ok'):
            raise RuntimeError('management_failed')
        return response['result']

    def close(self):
        try:
            if self.process.poll() is None:
                self.request('shutdown')
                self.process.stdin.close()
            self.process.wait(timeout=10)
        finally:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill(); self.process.wait()
            self.process.stdin.close(); self.process.stdout.close()
