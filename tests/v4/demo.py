"""本机合成演示：管理台 + 独立本体 + 真实 dsh + 模拟 Responses/OneBot。

PYTHONPATH=.. .venv/bin/python -m DeepSeekRP.tests.v4.demo
终端 Ctrl-C 清理所有临时状态；后台账号 demo，口令 synthetic-password。
"""
import asyncio
import json
import logging
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
import websockets
from .test_runtime import Provider, NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository


def main():
    logging.basicConfig(level=logging.INFO)
    with tempfile.TemporaryDirectory(prefix='pw-demo-') as root:
        provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[]
        thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start()
        os.environ['PW_DEMO_MODEL_KEY']='synthetic'
        app=Application(root,NODE)
        async def onebot(ws):
            await asyncio.sleep(1)
            await ws.send(json.dumps({'post_type':'message','message_type':'group','self_id':'demo-bot','user_id':'demo-person',
                'group_id':'demo-group','message_id':'m1','time':0,'message':[{'type':'text','data':{'text':'synthetic hello'}},{'type':'at','data':{'qq':'demo-bot'}}]}))
            async for raw in ws:
                request=json.loads(raw)
                await ws.send(json.dumps({'echo':request['echo'],'status':'ok','retcode':0,'data':{'message_id':'synthetic-out'}}))
        async def listen():return await websockets.serve(onebot,'127.0.0.1',0)
        server=asyncio.run_coroutine_threadsafe(listen(),app.loop).result()
        cfg=app.config.snapshot();cfg['value']['enabled']=True;cfg['value']['web']['port']=0
        cfg['value']['permissions']['master_accounts']=['demo-master']
        cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',id='synthetic',api_key_env='PW_DEMO_MODEL_KEY')
        cfg['value']['napcat'].update(enabled=True,url=f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}',bot_id='demo-bot')
        app.config.update(cfg['value'],cfg['revision'])
        app.control.configure_scope('demo-bot','group','demo-group','napcat',True)
        salt='03'*16;AdminRepository(app.db).save_account('demo',password_hash('synthetic-password',salt),salt,'demo-master')
        try:
            app.start()
            logging.info('Synthetic demo admin: http://127.0.0.1:%s/ (credentials documented in demo.py)',app.web.server_port)
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            async def stop():server.close();await server.wait_closed()
            asyncio.run_coroutine_threadsafe(stop(),app.loop).result()
            app.close();provider.shutdown();provider.server_close();thread.join()
            os.environ.pop('PW_DEMO_MODEL_KEY',None)


if __name__=='__main__':main()
