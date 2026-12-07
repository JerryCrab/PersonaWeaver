import tempfile
import unittest
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.admin import AdminService
from DeepSeekRP.personaweaver.storage import Conflict

class ManualTests(unittest.TestCase):
    def test_export_history_reset_and_removed_scope_clear(self):
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            try:
                admin=AdminService(app);actor={'username':'operator'}
                scope=app.control.configure_scope('bot','group','g','test',True)
                other=app.control.configure_scope('bot','group','other','test',True)
                value={'period_start':'2026-01-01','period_end':'2026-01-02','summary':'keep'}
                app.memory.apply(('bot','group','g'),'event','event',0,value,'event-1')
                app.memory.apply(('bot','group','g'),'event','event',1,{**value,'summary':'updated'},'event-2')
                app.memory.apply(('bot','group','other'),'event','other-event',0,value,'other-1')
                query=dict(bot_id='bot',scope_type='group',scope_id='g')
                exported=admin.memories(actor,{**query,'export':'1'})
                self.assertEqual(len(exported['tables']['event_versions']),2)
                history=admin.memories(actor,{**query,'kind':'event','id':'event','history':'1'})
                self.assertEqual([x['revision'] for x in history['items']],[2,1])
                admin.control(actor,{**query,'action':'clear_context','expected_generation':1})
                with self.assertRaises(PermissionError):app.tool(scope['session_id'],'read_memory',{'kind':'event','id':'event'},'stale')
                self.assertEqual(app.memory.read(('bot','group','g'),'event','event')['revision'],2)
                with self.assertRaises(ValueError):admin.control(actor,{**query,'action':'clear_scope_memory','expected_generation':2})
                self.assertEqual(app.memory.read(('bot','group','g'),'event','event')['revision'],2)
                self.assertEqual(app.memory.read(('bot','group','other'),'event','other-event')['revision'],1)
                self.assertFalse(hasattr(admin,'edit_memory'))
                admin.control(actor,{'action':'start'})
                with self.assertRaises(Conflict):admin.control(actor,{**query,'action':'clear_context','expected_generation':3})
            finally:app.close()
