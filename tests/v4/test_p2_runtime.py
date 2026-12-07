from DeepSeekRP.tests.v4.memory_fixtures import delete_fixture
"""Actual production driver, local Responses wire and durable cold recovery."""
import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from DeepSeekRP.tests.v4.test_runtime import Provider, NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.storage import Conflict
from DeepSeekRP.personaweaver.context_view import view


class P2RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.env=patch.dict(os.environ,{'PW_TEST_KEY':'synthetic'});self.env.start();self.addCleanup(self.env.stop)
        self.provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);self.provider.calls=[];self.provider.only_internal=True
        self.thread=threading.Thread(target=self.provider.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.provider.server_close);self.addCleanup(self.provider.shutdown)
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        cfg=self.app.config.snapshot();cfg['value']['model'].update(base_url=f'http://127.0.0.1:{self.provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic')
        self.app.config.update(cfg['value'],cfg['revision'])
        self.scope=self.app.control.configure_scope('bot','group','g','test',True)
        self.key=('bot','group','g');self.session=self.scope['session_id'];self.i=0

    def event(self,rev=0,text='部署向导 sentinel-old'):
        self.app.memory.apply(self.key,'event','e',rev,dict(summary=text,period_start='2026-01-01',period_end='2026-01-02'),f'edit-{rev}')

    def message(self,text='部署向导',segments=None):
        self.i+=1
        data=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id=f'm{self.i}',text=text,mentions=[],segments=segments or [])
        self.app.control.accept(data,'test');self.app._drain(self.scope['scope'])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
        return self.provider.calls[-1]

    def test_wire_dedupe_update_delete_cold_prefix_and_actual_context(self):
        self.event();first=self.message();second=self.message()
        self.assertEqual(json.dumps(second).count('sentinel-old'),1)
        self.assertEqual(first['tools'],second['tools'])
        self.assertEqual(first['input'],second['input'][:len(first['input'])])
        self.app.dsh.close();self.app.opened.clear()
        third=self.message()
        self.assertEqual(second['input'],third['input'][:len(second['input'])])
        self.event(1,'部署向导 sentinel-new');updated=self.message()
        self.assertNotIn('sentinel-old',json.dumps(updated));self.assertEqual(json.dumps(updated).count('sentinel-new'),1)
        delete_fixture(self.app.memory,self.key,'event','e',2,'delete');deleted=self.message()
        self.assertNotIn('sentinel-new',json.dumps(deleted))
        self.app.dsh.close();self.app.opened.clear();cold=self.message()
        self.assertNotIn('sentinel-new',json.dumps(cold))
        actual=view(self.app,dict(bot_id='bot',scope_type='group',scope_id='g'))
        self.assertEqual(actual['status'],'ready');self.assertEqual(actual['media']['count'],0)
        self.assertGreater(actual['measurement']['totalTokens'],0)
        self.assertEqual(actual['recall']['wake_count'],6)
        self.assertEqual(len(actual['requests']),6)
        self.assertTrue(all(x['loaded_at_token']>0 for x in actual['ledger']))
        self.assertTrue(all(r['status']=='complete' for r in actual['requests']))
        self.assertEqual(actual['requests'][0]['usage']['inputTokens'],10)
        self.assertNotIn('sentinel-new',json.dumps(actual['messages']))
        for call in self.provider.calls:
            self.assertEqual([x['content'] for x in call['input'] if x.get('role') in ('system','developer')],[self.app.personas.freeze(self.session,'bot')['rendered']])

    def test_original_images_order_followup_and_cold_restore(self):
        png=(Path(__file__).parents[2]/'agent_runtime/tests/synthetic.png').read_bytes()
        segments=[dict(type='text',text='before-image'),dict(type='image',inline=base64.b64encode(png).decode(),mime='image/png'),dict(type='text',text='after-image')]
        first=self.message('image',segments);second=self.message('detail question no new image')
        self.app.dsh.close();self.app.opened.clear();third=self.message('cold detail question')
        images=lambda call:[b for m in call['input'] for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='input_image']
        self.assertEqual(len(images(first)),1);self.assertEqual(images(first),images(second));self.assertEqual(images(first),images(third))
        self.assertIn(base64.b64encode(png).decode(),json.dumps(images(third)))
        text=json.dumps(third);self.assertLess(text.index('before-image'),text.index('input_image'));self.assertLess(text.index('input_image'),text.index('after-image'))
        actual=view(self.app,dict(bot_id='bot',scope_type='group',scope_id='g'))
        self.assertEqual((actual['media']['count'],actual['media']['bytes']),(1,len(png)))
        self.assertNotIn(base64.b64encode(png).decode(),json.dumps(actual))
        self.assertEqual(len(self.provider.calls),3)

    def test_unacknowledged_flush_replay_then_concurrent_edit_barrier(self):
        self.message('initialize system head');self.provider.calls.clear();self.event();dsh=self.app._ensure_dsh()
        plan=self.app.recall.plan(self.session,2,dict(text='部署向导',sender_id='person'))
        first=dsh.request('recall',session=self.session,plan=plan)
        # Simulate lost IPC acknowledgement: SQLite remains planned, dsh flush succeeded.
        dsh.process.kill();dsh.process.wait(timeout=5);self.app.opened.clear();dsh=self.app._ensure_dsh();dsh.request('open',session=self.session,resume=True);self.app.opened.add(self.session)
        repeated=dsh.request('recall',session=self.session,plan=plan);self.assertEqual(first,repeated)
        self.app.recall.commit(plan,repeated)
        self.event(1,'部署向导 concurrent-new')
        with self.assertRaises(Conflict):self.app.recall.check(self.session)
        with self.assertRaises(RuntimeError):dsh.request('prompt',session=self.session,policy='auto',seq=1,data=dict(text='blocked'))
        self.assertEqual(self.provider.calls,[])
        self.app.recall.synchronize(dsh,self.session)
        dsh.request('prompt',session=self.session,policy='auto',seq=2,data=dict(text='now-current'))
        self.assertNotIn('sentinel-old',json.dumps(self.provider.calls));self.assertIn('concurrent-new',json.dumps(self.provider.calls))

    def test_concurrent_edit_blocks_tool_send_and_following_request(self):
        self.app.stopped.set();self.app.scheduler.join();self.app.stopped.clear()
        cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
        self.event();self.provider.only_internal=False
        owner=self
        class EditOnFirstRequest(list):
            def append(self, item):
                super().append(item)
                if len(self)==1:owner.event(1,'部署向导 changed-during-model')
        self.provider.calls=EditOnFirstRequest()
        message=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='race',text='部署向导',segments=[])
        self.app.control.accept(message,'test');self.app._drain(self.scope['scope'])
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(self.app.control.status()['deliveries'],[])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'uncertain')
        self.app._refresh(self.session);self.assertEqual(len(self.provider.calls),1)
        self.provider.only_internal=True
        updated=self.message();self.assertIn('changed-during-model',json.dumps(updated));self.assertNotIn('sentinel-old',json.dumps(updated))

    def test_timer_no_model_wake_and_active_profile_absent_to_present(self):
        self.message('初始化')
        cfg=self.app.config.snapshot();cfg['value']['recall'].update(every_messages=3,interval_seconds=1)
        self.app.config.update(cfg['value'],cfg['revision'])
        self.app.memory.apply(self.key,'profile','person',0,dict(entries=[dict(entry_id='p',category='identity',text='profile-first-created',basis='self_report')]),'new-profile')
        self.app._refresh(self.session)
        self.assertEqual(len(self.provider.calls),1)
        context=view(self.app,dict(bot_id='bot',scope_type='group',scope_id='g'))
        self.assertIn('profile-first-created',json.dumps(context['messages']));self.assertEqual(context['recall']['wake_count'],1)
        self.message('second')
        self.assertEqual(json.dumps(self.provider.calls[-1]).count('profile-first-created'),1)
