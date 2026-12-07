"""T5 independent-review reproductions; only isolated state and injected local boundaries."""
import concurrent.futures
import tempfile
import unittest
from unittest.mock import Mock, patch
from DeepSeekRP.personaweaver.runtime import Application


class T5Tests(unittest.TestCase):
    def message(self, **values):
        return dict(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m',
                         mentions=['bot'],text='synthetic',segments=[{'type':'image','data':{'url':'https://invalid.test/image'}}]),**values)

    def enabled(self, app):
        config=app.config.snapshot();config['value']['enabled']=True
        app.config.update(config['value'],config['revision'])

    def test_restart_queued_require_executes_with_at_most_one_reminder(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            scope=app.control.configure_scope('bot','group','g','test',True)
            app.control.accept(self.message(segments=[]),'test');app.close()
            app=Application(root)
            try:
                dsh=Mock()
                dsh.request.side_effect=lambda method,**kw: {'measurement': {'nodes': [],'totalTokens':0},'media':{'count':0,'bytes':0}} if method=='context' else {'nodes': {}} if method=='recall' else {}
                with patch.object(app,'_ensure_dsh',return_value=dsh):
                    app._drain(scope['scope']);app._drain(scope['scope'])
                    app.control.recover();app._drain(scope['scope'])
                self.assertEqual([x.args[0] for x in dsh.request.call_args_list if x.args[0] not in ('diagnostics','context','recall')],['open','prompt','remind'])
                status=app.control.status()
                self.assertEqual(status['inputs'][0]['status'],'complete')
                self.assertEqual((status['obligations'][0]['status'],status['obligations'][0]['reminders']),('unsatisfied',1))
            finally:app.close()

    def test_ingress_preflight_no_media_and_transaction_recheck(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            # Keep the worker stopped, while exercising the actual admission entrypoint.
            app.stopped.set();app.scheduler.join();app.stopped.clear()
            try:
                with patch('DeepSeekRP.personaweaver.media.prepare',side_effect=AssertionError('media_fetch_reached')) as prepare:
                    with self.assertRaises(PermissionError):app.accept(self.message(),'test')
                    self.enabled(app)
                    with self.assertRaises(PermissionError):app.accept(self.message(),'test')
                    app.control.configure_scope('bot','group','g','test',False)
                    with self.assertRaises(PermissionError):app.accept(self.message(),'test')
                    app.control.configure_scope('bot','group','g','test',True)
                    with self.assertRaises(PermissionError):app.accept(self.message(),'napcat')
                    self.assertEqual(app.accept(self.message(sender_id='bot'),'test'),{'status':'ignored_self'})
                    first=app.control.accept(self.message(segments=[]),'test')
                    self.assertEqual(app.accept(self.message(),'test'),first)
                    app.control.finish(first['seq'],'complete')
                    self.assertEqual(app.accept(self.message(),'test'),{'seq':first['seq'],'status':'complete'})
                    prepare.assert_not_called()
                def revoke(message, limits):
                    self.assertEqual(limits,app.config.get()['media'])
                    app.control.configure_scope('bot','group','g','napcat',True)
                    return message
                with patch('DeepSeekRP.personaweaver.media.prepare',side_effect=revoke):
                    with self.assertRaises(PermissionError):app.accept(self.message(message_id='new'),'test')
                self.assertEqual(len(app.control.status()['inputs']),1)
                app.control.configure_scope('bot','group','g','test',True)
                with patch('DeepSeekRP.personaweaver.media.prepare',side_effect=lambda m,limits:{**m,'segments':[]}):
                    accepted=app.accept(self.message(message_id='valid'),'test')
                self.assertEqual(accepted['status'],'queued')
            finally:app.close()

    def test_scheduler_skips_100_disabled_scopes_and_caps_workers(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root);app.stopped.set();app.scheduler.join();app.stopped.clear()
            try:
                enabled=[]
                for i in range(106):
                    scope=app.control.configure_scope('bot','group',str(i),'test',True)
                    app.control.accept(self.message(scope_id=str(i),segments=[]),'test')
                    if i<100:app.control.configure_scope('bot','group',str(i),'test',False)
                    else:enabled.append(scope['scope'])
                self.enabled(app)
                with patch.object(app.stopped,'wait',side_effect=[False,True]), patch.object(app.pool,'submit',side_effect=lambda *a:concurrent.futures.Future()) as submit:
                    app._schedule()
                self.assertEqual([x.args[1] for x in submit.call_args_list],enabled[:4])
                self.assertEqual(len(app.active),4)
                app.control.accept(self.message(scope_id='100',message_id='second',segments=[]),'test')
                self.assertEqual(app.control.claim(enabled[0])['message_id'],'m')
                self.assertEqual(app.control.claim(enabled[0])['message_id'],'second')
                app.active.clear()
            finally:app.close()

    def test_retirement_initialization_and_dispatch_failures_are_terminal(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            try:
                scope=app.control.configure_scope('bot','group','g','test',True)
                for case in ('ensure','open','retire'):
                    with self.subTest(case=case):
                        dsh=Mock()
                        dsh.request.side_effect=lambda method,**kw: (_ for _ in ()).throw(RuntimeError('injected')) if method==case else {}
                        ensure=RuntimeError('injected') if case=='ensure' else None
                        with patch.object(app,'_ensure_dsh',return_value=dsh,side_effect=ensure) as start:
                            app.queue_retirement(scope['scope'],case,1,'memory')
                            with self.assertRaises(RuntimeError):app.retire_memory(scope['scope'],case,1,'memory')
                            status=app.retire_memory(scope['scope'],case,1,'memory')
                            self.assertEqual(status['status'],'uncertain' if case=='retire' else 'failed')
                            self.assertEqual(start.call_count,1)
                with app.db.transaction() as c:
                    self.assertEqual(c.execute("SELECT count(*) FROM retirement_operations WHERE status IN ('queued','running')").fetchone()[0],0)
            finally:app.close()
