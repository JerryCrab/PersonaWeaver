import concurrent.futures
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.admin import AdminService
from DeepSeekRP.personaweaver.config_switch import pending
from DeepSeekRP.personaweaver.storage import Conflict
from DeepSeekRP.personaweaver.diagnostics import view

class T6Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.app=Application(self.tmp.name)
        self.addCleanup(self.tmp.cleanup);self.addCleanup(self.app.close)
        self.admin=AdminService(self.app);self.actor={'username':'operator'}
        self.scope=self.app.control.configure_scope('bot','group','g','test',True)
        self.key=('bot','group','g')

    def body(self):
        snap=self.app.config.snapshot();snap['value']['model']['id']='new-model'
        return dict(action='switch_configuration',operation_id='switch',revision=snap['revision'],value=snap['value'],confirm_reset=True)

    def test_manual_switch_cas_idle_reset_and_old_binding(self):
        body=self.body();old=self.scope['session_id']
        with self.assertRaises(Conflict):self.admin.control(self.actor,{**body,'revision':'stale'})
        self.app.active['busy']=concurrent.futures.Future()
        with self.assertRaises(Conflict):self.admin.control(self.actor,body)
        self.app.active.clear()
        dsh=Mock();self.app.dsh=dsh;self.app.opened.add(old)
        result=self.admin.control(self.actor,body)
        self.assertEqual(result['status'],'complete');dsh.close.assert_called_once()
        new=self.app.control.scope(self.scope['scope']);self.assertEqual(new['generation'],2);self.assertNotEqual(new['session_id'],old)
        with self.assertRaises(PermissionError):self.app.tool(old,'read_memory',{'kind':'profile'},'old')
        self.assertIsNone(self.app.dsh);self.assertFalse(self.app.config.get()['enabled'])
        self.assertEqual(self.app.config.get()['model']['id'],'new-model')
        self.admin.control(self.actor,body)
        self.assertEqual(self.app.control.scope(new['scope'])['generation'],2)

    def test_configuration_write_failure_gates_start_and_recovers_on_restart(self):
        body=self.body()
        with patch.object(self.app.config,'_write',side_effect=OSError('injected')):
            with self.assertRaises(OSError):self.admin.control(self.actor,body)
        self.assertIsNotNone(pending(self.app))
        with self.assertRaises(Conflict):self.admin.control(self.actor,{'action':'start'})
        self.app.close();self.app=Application(self.tmp.name);self.addCleanup(self.app.close)
        self.assertIsNone(pending(self.app));self.assertEqual(self.app.config.get()['model']['id'],'new-model')
        self.assertEqual(self.app.control.scope(self.scope['scope'])['generation'],2)

    def test_removed_profile_clear_preserves_legacy_and_history(self):
        value={'entries':[{'entry_id':'entry','category':'identity','text':'private profile','basis':'self_report'}]}
        self.app.memory.apply(self.key,'profile','person',0,value,'original')
        with self.app.db.transaction() as c:
            c.execute("INSERT INTO person_memories_long_term VALUES('bot','group','g','person','Name','[]','legacy private',NULL,'time','','complete')")
        before=self.app.memory.read(self.key,'profile','person')
        with self.assertRaises(ValueError):self.admin.control(self.actor,dict(action='clear_person_profile',bot_id='bot',scope_type='group',scope_id='g',person_id='person',expected_generation=1))
        self.assertEqual(self.app.memory.read(self.key,'profile','person'),before)
        self.assertEqual(self.app.control.scope(self.scope['scope'])['generation'],1)

    def test_interrupted_diagnostic_recovery_does_not_invent_usage(self):
        message=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m',segments=[])
        seq=self.app.control.accept(message,'test')['seq']
        with self.app.db.transaction() as c:c.execute("INSERT INTO runtime_diagnostics(session_id,input_seq,phase,status,elapsed_ms,error_code,events_json,created_at) VALUES(?,?,'prompt','running',0,'','[]','time')",(self.scope['session_id'],seq))
        self.app.close();self.app=Application(self.tmp.name);self.addCleanup(self.app.close)
        result=view(self.app,dict(bot_id='bot',scope_type='group',scope_id='g'))
        self.assertEqual(result['items'][0]['status'],'uncertain');self.assertEqual(result['items'][0]['events'],[])
        self.assertEqual(view(self.app,dict(bot_id='bot',scope_type='group',scope_id='other'))['items'],[])

    def test_real_dsh_switch_and_failure_diagnostics_without_content(self):
        import os, threading
        from http.server import ThreadingHTTPServer
        from .test_runtime import Provider, NODE
        provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];provider.only_internal=True
        thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start()
        self.app.node=NODE
        try:
            with patch.dict(os.environ,{'PW_TEST_KEY':'DO_NOT_EXPORT_SECRET'}):
                snap=self.app.config.snapshot();snap['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='original-model')
                self.app.config.update(snap['value'],snap['revision'])
                message=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='before',text='DO_NOT_EXPORT_CHAT',segments=[])
                self.app.control.accept(message,'test');self.app._drain(self.scope['scope'])
                self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
                self.admin.control(self.actor,self.body())
                self.app.control.accept({**message,'message_id':'after'},'test');self.app._drain(self.scope['scope'])
                request=provider.calls[-1]
                self.assertEqual(request['model'],'new-model')
                # v4.0.1首部包含协议、人格及绑定环境；必须对应新session的持久冻结值。
                current=self.app.control.scope(self.scope['scope'])['session_id']
                with self.app.db.transaction(read_only=True) as c:
                    frozen=c.execute('SELECT rendered FROM epoch_personas WHERE session_id=?',(current,)).fetchone()['rendered']
                self.assertEqual([x for x in request['input'] if x.get('role')=='system'],[{'role':'system','content':frozen}])
                self.assertIn(self.app.personas.get('bot')['rendered'],frozen)
                self.assertLess(frozen.index('第一部分：元任务与消息协议'),frozen.index('第二部分：核心人格'))
                self.assertLess(frozen.index('第二部分：核心人格'),frozen.index('第三部分：服务端绑定环境'))
                # New session has a single input, not the old session history.
                self.assertEqual(len([x for x in request['input'] if x.get('role')=='user']),1)
                provider.fail_requests=True
                self.app.control.accept({**message,'message_id':'failure'},'test');self.app._drain(self.scope['scope'])
                report=view(self.app,dict(bot_id='bot',scope_type='group',scope_id='g'))
                self.assertEqual(report['items'][0]['status'],'failed')
                self.assertTrue(any(e.get('type')=='assistant/attempt' for e in report['items'][0]['events']))
                self.assertTrue(any(e.get('usage',{}).get('inputTokens')==10 for row in report['items'] for e in row['events']))
                for secret in ('DO_NOT_EXPORT_CHAT','DO_NOT_EXPORT_SECRET','internal text','injected provider failure'):
                    self.assertNotIn(secret,json.dumps(report))
        finally:provider.shutdown();provider.server_close();thread.join()

    def test_switch_pending_delivery_and_post_replace_failure(self):
        body=self.body()
        self.app.control.prepare_delivery(self.scope['session_id'],'pending',{'text':'synthetic'})
        with self.assertRaises(Conflict):self.admin.control(self.actor,body)
        self.app.control.settle_delivery('pending',{'status':'unknown'})
        update=self.app.config.update
        def after_replace(*args):
            update(*args)
            raise OSError('after durable file replace')
        with patch.object(self.app.config,'update',side_effect=after_replace):
            with self.assertRaises(OSError):self.admin.control(self.actor,body)
        self.assertEqual(self.app.config.get()['model']['id'],'new-model')
        self.assertIsNotNone(pending(self.app))
        self.admin.control(self.actor,{'action':'resume_config_switch'})
        self.assertIsNone(pending(self.app));self.assertEqual(self.app.control.scope(self.scope['scope'])['generation'],2)
