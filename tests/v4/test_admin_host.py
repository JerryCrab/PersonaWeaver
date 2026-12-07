import asyncio
import base64
from pathlib import Path
import json
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.media import prepare
from DeepSeekRP.personaweaver.config import validate, DEFAULT
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
from DeepSeekRP.adapters.olivos.thin import ThinBridge, segments


class AdminHostTests(unittest.TestCase):
    def test_web_auth_csrf_and_no_command_route(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master']
            app.config.update(cfg['value'],cfg['revision'])
            salt='01'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
            app.start();url=f'http://127.0.0.1:{app.web.server_port}'
            def request(path,body=None,cookie='',csrf=''):
                headers={'Origin':url,'Content-Type':'application/json','Cookie':cookie,'X-CSRF-Token':csrf}
                return urllib.request.urlopen(urllib.request.Request(url+path,data=None if body is None else json.dumps(body).encode(),headers=headers),timeout=5)
            try:
                with self.assertRaises(urllib.error.HTTPError) as caught:request('/api/status')
                self.assertEqual(caught.exception.code,401)
                response=request('/api/auth/login',{'username':'admin','password':'synthetic-password'})
                cookie=response.headers['Set-Cookie'].split(';')[0];data=json.load(response);csrf=data['csrf']
                with self.assertRaises(urllib.error.HTTPError) as caught:request('/api/control',{'action':'start'},cookie)
                self.assertEqual(caught.exception.code,401)
                self.assertTrue(json.load(request('/api/control',{'action':'start'},cookie,csrf))['enabled'])
                with self.assertRaises(urllib.error.HTTPError) as caught:request('/api/commands',{'command':'.ai stop'},cookie,csrf)
                self.assertEqual(caught.exception.code,404)
                self.assertTrue(app.config.get()['enabled'])
                isolated=json.load(request('/api/test',{'silent':True},cookie,csrf));self.assertEqual(isolated['simulated_sends'],0)
            finally:app.close()

    def test_host_ledger_replay_and_stale_generation(self):
        # 不启动网络线程，只测试发送执行器的持久账本与长期能力。
        import sqlite3
        with tempfile.TemporaryDirectory() as root:
            bridge=ThinBridge.__new__(ThinBridge);bridge.ledger=root+'/ledger';bridge.generation='new';bridge.stopped=threading.Event()
            with sqlite3.connect(bridge.ledger) as c:c.execute('CREATE TABLE sends(id TEXT PRIMARY KEY,payload TEXT NOT NULL,accepted INTEGER NOT NULL)')
            sends=[];bridge.sender=lambda *args:sends.append(args)
            data={'generation':'new','id':'d','scope_type':'group','scope_id':'g','text':'hello'}
            self.assertFalse(bridge.execute({**data,'generation':'old'}))
            self.assertTrue(bridge.execute(data));self.assertTrue(bridge.execute(data));self.assertEqual(len(sends),1)
            bridge.sender=lambda *args: (_ for _ in ()).throw(OSError('synthetic'))
            self.assertFalse(bridge.execute({**data,'id':'unknown'}))
            bridge.sender=lambda *args:sends.append(args)
            self.assertFalse(bridge.execute({**data,'id':'unknown'}));self.assertEqual(len(sends),1)

    def test_media_and_segment_order(self):
        parts=segments('before[OP:at,id=1][CQ:reply,id=2][CQ:image,file=remote]after')
        self.assertEqual([x['type'] for x in parts],['text','at','reply','image','text'])
        png=Path(__file__).parents[2]/'agent_runtime/tests/synthetic.png'
        raw=png.read_bytes()
        message={'segments':[parts[0],{'type':'image','data':{'file':'base64://'+base64.b64encode(raw).decode()}},parts[-1]]}
        value=prepare(message)
        self.assertEqual(base64.b64decode(value['segments'][1]['inline']),raw)
        self.assertEqual(value['segments'][0],parts[0]);self.assertEqual(value['segments'][-1],parts[-1])
        with self.assertRaises(ValueError):prepare({'segments':[{'type':'image','data':{'file':'/remote/machine/file.png'}}]})

    def test_queued_retirement_cancellation_does_not_start_model(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            try:
                scope=app.control.configure_scope('b','group','g','test',True)
                result=app.queue_retirement(scope['scope'],'op',3,'memory')
                self.assertEqual(result['status'],'queued')
                self.assertEqual(app.cancel_retirement('op')['status'],'cancelled')
                self.assertIsNone(app.dsh)
            finally:app.close()

    def test_config_rejects_secrets_and_unknown_fields(self):
        import copy
        cfg=copy.deepcopy(DEFAULT);cfg['model']['base_url']='https://secret@example.test/v1'
        with self.assertRaises(ValueError):validate(cfg)
        cfg=copy.deepcopy(DEFAULT);cfg['model']['api_key']='secret'
        with self.assertRaises(ValueError):validate(cfg)

class EntrypointTests(unittest.TestCase):
    def test_save_stop_only_close_bridge(self):
        from DeepSeekRP import main
        class FakeBridge:
            closed=0
            def close(self):self.closed+=1
        previous=main._adapter;bridge=FakeBridge();main._adapter=bridge
        try:
            main.Event.save(None,None);main.Event.stop(None,None);main.Event.exit(None,None)
            self.assertEqual(bridge.closed,1);self.assertIsNone(main._adapter)
        finally:main._adapter=previous
