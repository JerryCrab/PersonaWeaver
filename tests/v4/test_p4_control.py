"""P4持久接纳容量及管理入口关闭；主网络/轮换回归在test_p4_runtime。"""
import tempfile
import unittest
from unittest.mock import patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.storage import Conflict
from DeepSeekRP.personaweaver.admin import AdminService

class PressureTests(unittest.TestCase):
    def test_queue_capacity_restart_and_removed_controls_have_no_effect(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.object(Application,'_schedule',lambda self:None):app=Application(root)
            cfg=app.config.snapshot();cfg['value']['rotation']['queue_capacity']=2;cfg['value']['enabled']=True;app.config.update(cfg['value'],cfg['revision'])
            row=app.control.configure_scope('b','group','g','test',True)
            def message(i):return dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=str(i),text='合成排队',segments=[])
            app.accept(message(1),'test');app.accept(message(2),'test')
            with self.assertRaises(Conflict):app.accept(message(3),'test')
            for metrics in ({'measurement':{'totalTokens':0},'media':{'count':cfg['value']['rotation']['media_count']+1,'bytes':0}},{'measurement':{'totalTokens':0},'media':{'count':0,'bytes':cfg['value']['rotation']['media_bytes']+1}}):
                self.assertEqual(app.rotations.pressure(row,metrics),'hard_watermark')
                self.assertIsNone(app.control.claim(row['scope']))
            app.close()
            with patch.object(Application,'_schedule',lambda self:None):app=Application(root)
            try:
                with self.assertRaises(Conflict):app.accept(message(3),'test')
                admin=AdminService(app)
                for action in ('clear_person_profile','clear_scope_memory'):
                    with self.assertRaises(ValueError):admin.control({'username':'synthetic'},{'action':action,'bot_id':'b','scope_type':'group','scope_id':'g'})
                self.assertFalse(hasattr(admin,'edit_memory'));self.assertFalse(hasattr(app.memory,'delete'))
                self.assertEqual(app.control.scope(row['scope'])['generation'],row['generation'])
                self.assertEqual(len(app.control.status()['inputs']),2)
            finally:app.close()
