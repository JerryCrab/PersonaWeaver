"""Host-local presentation and Chinese contracts; temporary synthetic state only."""
import contextlib
import copy
import json
import os
from pathlib import Path
import re
import time
import unittest
from unittest.mock import patch
from datetime import datetime
from DeepSeekRP.personaweaver.time_display import local_time,project,display_catalog
from DeepSeekRP.personaweaver.prompts import DEFAULTS,PURPOSES
from DeepSeekRP.personaweaver.memory_contract import write_schema,CONTRACT

@contextlib.contextmanager
def host_zone(zone):
    try:
        with patch.dict(os.environ,{'TZ':zone}):
            time.tzset()
            yield
    finally:time.tzset()

class PresentationTests(unittest.TestCase):
    def test_absolute_offsets_boundaries_dst_and_unknown(self):
        with host_zone('Asia/Kathmandu'):
            values=['2026-01-01T20:30:00.123456Z','2026-01-02T04:30:00.123456+08:00','2026-01-01T15:30:00.123456-05:00']
            for v in values:
                result=local_time(v);self.assertEqual(result,'2026-01-02T02:15:00.123456+05:45');self.assertEqual(datetime.fromisoformat(result),datetime.fromisoformat(v.replace('Z','+00:00')))
            self.assertEqual(local_time('2026-01-01'),'2026-01-01')
            self.assertEqual(local_time('2026-01-01T20:30:00'),'2026-01-01T20:30:00（时区未记录，未转换）')
            self.assertEqual(local_time('not-time'),'not-time')
            self.assertEqual(local_time(0),'1970-01-01T05:30:00+05:30') # historical Nepal offset, not today's offset
        with host_zone('America/New_York'):
            self.assertEqual(local_time('2026-03-08T06:59:00Z'),'2026-03-08T01:59:00-05:00')
            self.assertEqual(local_time('2026-03-08T07:01:00Z'),'2026-03-08T03:01:00-04:00')
            self.assertEqual(local_time('2026-11-01T05:30:00Z'),'2026-11-01T01:30:00-04:00')
            self.assertEqual(local_time('2026-11-01T06:30:00Z'),'2026-11-01T01:30:00-05:00')
    def test_projection_no_storage_or_timer_mutation(self):
        original={'timestamp':'2026-01-01T20:30:00Z','text':'2026-01-01T20:30:00Z','elapsed_ms':123,'retry_at':1790000000,'period':{'start':'2026-01-01','end':'2026-01-02'},'nested':[{'created_at':'2026-01-01T20:30:00Z'}]};saved=copy.deepcopy(original)
        with host_zone('Asia/Kathmandu'):
            result=project(original);self.assertEqual(original,saved);self.assertEqual(result['timestamp'],'2026-01-02T02:15:00+05:45');self.assertEqual(result['text'],saved['text']);self.assertEqual(result['retry_at'],saved['retry_at']);self.assertEqual(result['elapsed_ms'],123);self.assertEqual(result['period'],saved['period'])
            catalog=display_catalog({'content':json.dumps(original),'time':0});self.assertIn(original['timestamp'],catalog);self.assertIn('0',catalog)
    def test_all_prompts_and_nested_tool_descriptions(self):
        self.assertEqual(set(DEFAULTS),set(PURPOSES));self.assertEqual(len(DEFAULTS),20)
        for name,text in DEFAULTS.items():self.assertRegex(text,'[\u4e00-\u9fff]',name);self.assertGreater(len(text),70,name)
        tools=json.loads(Path('agent_runtime/contracts/product-tools.json').read_text());self.assertEqual(len(tools),10)
        def check(schema,path):
            for key,value in schema.get('properties',{}).items():
                self.assertRegex(value.get('description',''),'[\u4e00-\u9fff]',path+'.'+key);check(value,path+'.'+key)
            if 'items' in schema:check(schema['items'],path+'[]')
        for tool in tools:
            self.assertRegex(tool['description'],'[\u4e00-\u9fff]');check(tool['parameters'],tool['name'])
            if tool['name'] in ('apply_event_memory','apply_profile_memory','apply_knowledge_memory'):self.assertEqual(tool['parameters'],write_schema(tool['name'].split('_')[1]))
        for note in CONTRACT['notes']:self.assertRegex(note,'[\u4e00-\u9fff]')
        self.assertIn('无需先读记忆',DEFAULTS['extract_event']);self.assertIn('无需预读',DEFAULTS['extract_knowledge']);self.assertIn('revision=0',DEFAULTS['extract_profile']);self.assertIn('corrects_failures',DEFAULTS['extract_common']);self.assertIn('不重新读取或重试',DEFAULTS['persona_evolution'])

    def test_defaults_do_not_overwrite_custom_or_frozen_templates(self):
        import tempfile
        from DeepSeekRP.personaweaver.runtime import Application
        with tempfile.TemporaryDirectory() as root:
            app=Application(root)
            try:
                custom='合成用户自定义协议，必须保留。'
                app.prompts.save('context_protocol',custom,1)
                old=app.prompts.freeze('epoch:synthetic-old')
                app.prompts.save('context_protocol',DEFAULTS['context_protocol'],2)
                self.assertEqual(app.prompts.freeze('epoch:synthetic-old'),old)
                self.assertEqual(app.prompts.freeze('epoch:synthetic-new')['context_protocol'],DEFAULTS['context_protocol'])
                app.prompts.save('reminder',custom,1)
            finally:app.close()
            app=Application(root)
            try:self.assertEqual(app.prompts.current('reminder'),custom);self.assertEqual(app.prompts.freeze('epoch:synthetic-old'),old)
            finally:app.close()
