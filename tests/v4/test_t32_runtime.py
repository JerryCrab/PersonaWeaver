"""Real dsh and captured loopback Responses requests; no real model/platform."""
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
from DeepSeekRP.adapters.olivos.thin import OlivOSAdapter
from DeepSeekRP.tests.v4 import test_v401_wire as fixture
from DeepSeekRP.tests.v4.test_t32 import host_zone
from DeepSeekRP.adapters.napcat.client import normalize
from DeepSeekRP.personaweaver.request_evidence import view,body

class LocalTimeWireTests(unittest.TestCase):
    setUp=fixture.V401Wire.setUp
    tearDown=fixture.V401Wire.tearDown
    def test_actual_host_time_equivalent_inputs_tools_and_frozen_child(self):
        with host_zone('Asia/Kathmandu'):
            cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
            values=['2026-01-01T20:30:00Z','2026-01-02T04:30:00+08:00']
            for i,stamp in enumerate(values):
                data=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id=f'tz{i}',timestamp=stamp,text='合成时区测试',segments=[])
                self.app.accept(data,'test');self.app._drain(self.row['scope'])
                self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
            data=normalize(dict(post_type='message',message_type='group',self_id='bot',user_id='person',group_id='g',message_id='nap-tz',time=1767299400,message=[{'type':'text','data':{'text':'合成平台时间'}}]))
            self.app.accept(data,'test');self.app._drain(self.row['scope'])
            captured=[];adapter=OlivOSAdapter();adapter.clients['bot']=SimpleNamespace(enqueue=lambda m:captured.append(m) or True,socket=None,policy=[])
            event=SimpleNamespace(bot_info=SimpleNamespace(id='bot'),data=SimpleNamespace(user_id='person',group_id='g',message_id='oliv-tz',sender={},message='合成 OlivOS 时间'))
            with patch('DeepSeekRP.adapters.olivos.thin.datetime') as clock:
                clock.now.return_value=datetime.fromisoformat('2026-01-01T20:30:00+00:00')
                self.assertTrue(adapter.handle(event,True,None,None))
            self.app.accept(captured[0],'test');self.app._drain(self.row['scope'])
            self.app.dsh.request('job_notice',session=self.row['session_id'],job='synthetic-time',data={'created_at':'2026-01-01T20:30:00Z','status':'complete'})
            self.app.accept(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='notice-time',timestamp='2026-01-01T20:30:00',text='通知读取',segments=[]),'test');self.app._drain(self.row['scope'])
            request=json.loads(self.provider.raw[-1]);chats=[]
            for m in request['input']:
                if m.get('role')!='user':continue
                for b in m.get('content',[]):
                    try:v=json.loads(b.get('text',''))
                    except (ValueError,AttributeError):continue
                    if v.get('kind')=='group':chats.append(v['data'])
            stamps={m['message_id']:m['timestamp'] for m in chats}
            self.assertEqual(stamps['oliv-tz'],'2026-01-02T02:15:00+05:45');self.assertEqual(stamps['notice-time'],'2026-01-01T20:30:00（时区未记录，未转换）')
            self.assertIn('2026-01-02T02:15:00+05:45',next(b['text'] for m in request['input'] if m.get('role')=='user' for b in m.get('content',[]) if 'synthetic-time' in b.get('text','')))
            self.assertEqual(stamps['tz0'],stamps['tz1']);self.assertEqual(stamps['tz0'],'2026-01-02T02:15:00+05:45')
            self.assertEqual(datetime.fromisoformat(stamps['nap-tz']).timestamp(),1767299400)
            with self.app.db.transaction(read_only=True) as c:
                saved=json.loads(c.execute("SELECT payload FROM inputs WHERE message_id='tz0'").fetchone()[0]);self.assertEqual(saved['timestamp'],values[0])
            for tool in request['tools']:self.assertRegex(tool['description'],'[\u4e00-\u9fff]')
            deck=next(t for t in request['tools'] if t['name']=='draw_cards');self.assertIn('deck_id',deck['description']);self.assertIn('tarot',deck['description']);self.assertIn('同一启动快照',deck['description'])
            self.assertIn('无需预读',json.dumps(request,ensure_ascii=False))
            q=dict(bot_id='bot',scope_type='group',scope_id='g',session=self.row['session_id'])
            latest=view(self.app,q)['items'][0];self.assertEqual(body(self.app,latest['body_hash']).encode(),self.provider.raw[-1])
            # Exact read through the real domain endpoint presents event time without rewriting it.
            self.app.memory.apply(('bot','group','g'),'event','tz-event',0,dict(summary='合成时间事件',period_start='2026-01-01T20:30:00Z',period_end='2026-01-01T21:30:00Z'),'tz-seed')
            from urllib.request import Request,urlopen
            payload=dict(version=1,session=self.row['session_id'],method='read_memory',args={'kind':'event','id':'tz-event'},operation_id='tz-read')
            with urlopen(Request(self.app.domain.url,data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+self.app.dsh.domain_token,'Content-Type':'application/json'})) as response:read=json.load(response)['result']
            self.assertEqual(read['period']['start'],'2026-01-02T02:15:00+05:45')
            self.assertEqual(self.app.memory.read(('bot','group','g'),'event','tz-event')['period_start'],'2026-01-01T20:30:00Z')
            # Production fork inherits the already presented time without mutating its instant.
            self.app.jobs.request(self.row['session_id'],dict(kind='person',target_person_id='person',instruction='合成只读时间检查'),'tz-job',manual=True)
            self.app.jobs.run('tz-job')
            child=json.loads(self.provider.raw[-1]);self.assertIn('2026-01-02T02:15:00+05:45',json.dumps(child));self.assertIn('后台提取分支',json.dumps(child,ensure_ascii=False))
