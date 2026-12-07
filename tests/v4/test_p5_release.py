"""真实临时目录演练：schema11副本迁移、全状态备份与匹配组合回滚。"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.release import snapshot,restore,hashes
from DeepSeekRP.personaweaver.migrate import migrate
from DeepSeekRP.scripts.verify_migration import verify
from DeepSeekRP.personaweaver.admin import AdminService

class ReleaseTests(unittest.TestCase):
 def test_migration_snapshot_full_restore_and_refuse_live_or_tampered(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source=root/'old.sqlite'
   with sqlite3.connect(source) as c:
    c.executescript(Path('tests/v4/schema11.sql').read_text());c.execute("INSERT INTO schema_meta VALUES('schema_version','11')")
    c.execute("INSERT INTO knowledge_memories VALUES('b','group','g',8,'now')")
    c.execute("INSERT INTO knowledge_entries VALUES('b','group','g','k','term_definition','合成正文','definition','[]','active','now','now')")
    c.execute("INSERT INTO person_profiles VALUES('b','group','g','p','合成人物',4,'now')")
    c.execute("INSERT INTO event_memories(bot_id,scope_type,scope_id,period_start,period_end,participants_json,keywords_json,summary,entries_json,extraction_status,created_at,updated_at,event_id,revision) VALUES('b','group','g','2026-01-01','2026-01-02','[]','[]','合成事件','[]','complete','now','now','e',7)")
   old=source.read_bytes();report=verify(source);self.assertTrue(report['all_preserved_columns_verified'])
   state=root/'state';migrate(source,state/'memory.sqlite');self.assertEqual(source.read_bytes(),old)
   app=Application(state)
   try:
    app.prompts.save('summary','副本模板版本',1)
    (state/'dsh').mkdir();(state/'dsh/synthetic-session').write_bytes(b'synthetic native state placeholder')
    with self.assertRaises(ValueError):snapshot(state,root/'live-backup')
   finally:app.close()
   snapshot(state,root/'backup');restore(root/'backup',root/'restored');self.assertEqual(hashes(state),hashes(root/'restored'))
   with patch('DeepSeekRP.personaweaver.release.combination',return_value={'mismatch':'x'}),self.assertRaises(ValueError):restore(root/'backup',root/'wrong-release')
   (root/'backup/config.json').write_text('{}')
   with self.assertRaises(ValueError):restore(root/'backup',root/'tampered')
   self.assertEqual(source.read_bytes(),old)

 def test_every_editable_parameter_roundtrip_and_disk_reopen(self):
  import copy
  from DeepSeekRP.personaweaver.config import ConfigService
  from DeepSeekRP.personaweaver.settings import fields
  with tempfile.TemporaryDirectory() as tmp:
   app=Application(tmp);admin=AdminService(app);actor={'username':'synthetic','master_account':'synthetic-master'}
   try:
    from DeepSeekRP.personaweaver.overview import save,catalog
    start=app.config.snapshot();start['value']['permissions']['master_accounts']=['synthetic-master'];start['value']['napcat']['bot_id']='synthetic-bot';app.config.update(start['value'],start['revision'])
    original=app.config.get();checked=[]
    def save_field(value,revision,path):
     if path in ('napcat.bot_id','permissions.master_accounts'):
      save(app,actor,dict(bot_id=value['napcat']['bot_id'],master_accounts=value['permissions']['master_accounts'],scopes=[],revision=catalog(app)['revision'],confirm_bot_change=True))
      return app.config.snapshot()
     return admin.save_config(actor,value,revision)
    # 此表驱动用例只验证配置合同/落盘，不连接可能存在的旧平台；实际接线另由制品E2E验证。
    with patch.object(app,'apply_connections',return_value=None):
     for item in fields():
      if item['readonly']:continue
      cfg=app.config.snapshot();value=copy.deepcopy(original);target=value;parts=item['path'].split('.')
      for key in parts[:-1]:target=target[key]
      old=target[parts[-1]]
      new=not old if type(old) is bool else old+1 if type(old) is int else ['synthetic-master','additional-master'] if isinstance(old,list) else old+'P5'
      if item['range'] and type(old) is int and old==item['range'][1]:new=old-1
      if item['path']=='model.base_url':new='http://127.0.0.1:9/v1'
      if item['path']=='napcat.url':new='ws://127.0.0.1:9'
      target[parts[-1]]=new
      saved=save_field(value,cfg['revision'],item['path'])
      self.assertEqual(saved['value'],value,item['path'])
      self.assertEqual(ConfigService(app.config.path).get(),value,item['path'])
      save_field(original,saved['revision'],item['path'])
      checked.append(item['path'])
    self.assertEqual(len(checked),len([f for f in fields() if not f['readonly']]))
   finally:app.close()

 def test_scope_configuration_cas(self):
  from DeepSeekRP.personaweaver.storage import Conflict
  with tempfile.TemporaryDirectory() as tmp:
   app=Application(tmp);admin=AdminService(app);actor={'username':'synthetic'}
   body=dict(action='scope',bot_id='b',scope_type='group',scope_id='g',adapter='napcat',enabled=False,silent=False)
   try:
    first=admin.control(actor,body)['scopes'][0]
    with self.assertRaises(Conflict):admin.control(actor,{**body,'enabled':True})
    updated=admin.control(actor,{**body,'revision':first['revision'],'enabled':True})
    self.assertTrue(updated['scopes'][0]['enabled'])
    with self.assertRaises(Conflict):admin.control(actor,{**body,'revision':first['revision']})
   finally:app.close()

 def test_configuration_application_failure_visible_and_restart_admin_available(self):
  with tempfile.TemporaryDirectory() as tmp:
   app=Application(tmp)
   try:
    cfg=app.config.snapshot();cfg['value']['web']['port']=0;app.config.update(cfg['value'],cfg['revision']);app.start()
    cfg=app.config.snapshot();cfg['value']['bridge'].update(enabled=True,token_env='PW_P5_DELIBERATELY_ABSENT')
    result=AdminService(app).save_config({'username':'synthetic'},cfg['value'],cfg['revision'])
    self.assertTrue(result['application']['saved']);self.assertEqual(result['application']['connections']['status'],'failed')
   finally:app.close()
   app=Application(tmp)
   try:
    app.start();self.assertTrue(app.web.started);self.assertEqual(app.connection_application['status'],'failed')
   finally:app.close()
