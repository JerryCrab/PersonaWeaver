"""P4 人格独立仓储：合成库，版本/身份/旧文本边界。"""
import tempfile
import unittest
from DeepSeekRP.personaweaver.storage import Database,Conflict
from DeepSeekRP.personaweaver.persona import Personas,TEMPLATE,GUIDANCE,validate,render

class PersonaTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.service=Personas(Database(self.tmp.name+'/db.sqlite'))

    def test_initialize_bots_freeze_and_compare_swap(self):
        p=self.service;a=p.get('a');p.get('b')
        env=dict(bot_id='a',scope_type='group',scope_id='synthetic',adapter='napcat')
        epoch=p.freeze('s','a',environment=env)
        value={**a['value'],'姓名':'新名字','外貌':['合成示例']}
        p.save('a',value,1)
        self.assertEqual(p.get('a')['revision'],2)
        self.assertEqual(p.get('b')['value'],TEMPLATE)
        self.assertEqual(p.freeze('s','a'),epoch)
        self.assertEqual(p.freeze('next','a',environment=env)['revision'],2)
        self.assertIn(render(value),p.freeze('other-scope','a',environment=env)['rendered'])
        with self.assertRaises(Conflict):p.save('a',value,1)
        with self.assertRaises(Conflict):p.freeze('s','b')
        for text in GUIDANCE.values():self.assertEqual(render(value).count(text),1)
        self.assertEqual(Personas(p.db).get('a')['value'],value)

    def test_validation_and_explicit_legacy_confirmation(self):
        p=self.service;p.get('a');p.import_legacy('合成旧原文，未知部分保留')
        p.import_legacy('合成旧原文，未知部分保留')
        self.assertEqual(len(p.legacy()),1)
        self.assertEqual(p.get('a')['value'],TEMPLATE)
        p.confirm_legacy('a',p.legacy()[0]['operation_id'],1)
        self.assertEqual(p.get('a')['value']['旧人格原文'],'合成旧原文，未知部分保留')
        for key in TEMPLATE:
            value=dict(TEMPLATE);value.pop(key)
            with self.assertRaises(ValueError):validate(value)
        for value in [{**TEMPLATE,'姓名':[]},{**TEMPLATE,'性格':'string'},{**TEMPLATE,'扩展':42},{**TEMPLATE,'姓名':'x'*81}]:
            with self.assertRaises(ValueError):validate(value)

    def test_duplicate_json_fields_and_new_bot_template_are_explicit(self):
        import json
        from DeepSeekRP.adapters.web.server import unique_object
        with self.assertRaises(ValueError):json.loads('{"value":{"姓名":"a","姓名":"b"}}',object_pairs_hook=unique_object)
        with self.assertRaises(ValueError):validate({**TEMPLATE,' 姓名':'ambiguous'})
        self.service.get('a');self.service.save('a',{**TEMPLATE,'姓名':'改名'},1)
        self.assertEqual(self.service.get('new-bot')['value'],TEMPLATE)
        self.assertEqual(self.service.get('a')['value']['姓名'],'改名')
