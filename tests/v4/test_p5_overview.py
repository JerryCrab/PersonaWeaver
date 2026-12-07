"""T16：整批作用域 CAS、历史只读、配置故障冷恢复和旧库可运行迁移。"""
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.overview import catalog,save,writable
from DeepSeekRP.personaweaver.storage import Conflict
from DeepSeekRP.personaweaver.migration_test import prepare,check

ACTOR=dict(username='admin',master_account='master')
def scope(ident='g',kind='group',enabled=False):return dict(scope_type=kind,scope_id=ident,adapter='olivos',enabled=enabled,silent=True)

class OverviewTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.app=Application(self.tmp.name);self.addCleanup(self.app.close)
  cfg=self.app.config.snapshot();cfg['value']['permissions']['master_accounts']=['master'];self.app.config.update(cfg['value'],cfg['revision'])
 def body(self,bot='b',rows=None):return dict(bot_id=bot,scopes=rows if rows is not None else [scope()],master_accounts=['master'],revision=catalog(self.app)['revision'])
 def test_batch_cas_invalid_row_and_pause_have_no_partial_changes(self):
  save(self.app,ACTOR,self.body(rows=[scope(),scope('p','private')]))
  before=catalog(self.app);bad=self.body(rows=[scope('new'),scope('')])
  with self.assertRaises(ValueError):save(self.app,ACTOR,bad)
  self.assertEqual(catalog(self.app),before)
  stale=self.body();self.app.control.configure_scope('b','group','g','olivos',False,False)
  with self.assertRaises(Conflict):save(self.app,ACTOR,stale)
  cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
  with self.assertRaises(Conflict):save(self.app,ACTOR,self.body())
  self.assertEqual(len(catalog(self.app)['scopes']),2)
 def test_remove_readd_and_bot_switch_preserve_identity_and_guard_writes(self):
  save(self.app,ACTOR,self.body(rows=[scope(),scope('p','private')]))
  initial=catalog(self.app)['scopes'][0];old_session=initial['session_id']
  save(self.app,ACTOR,self.body(rows=[scope('p','private')]))
  removed=next(r for r in catalog(self.app)['scopes'] if r['scope_id']=='g')
  self.assertEqual(removed['session_id'],old_session);self.assertTrue(removed['readonly']);self.assertFalse(removed['enabled'])
  with self.assertRaises(PermissionError):writable(self.app,'b','group','g')
  save(self.app,ACTOR,self.body())
  readded=next(r for r in catalog(self.app)['scopes'] if r['scope_id']=='g')
  self.assertNotEqual(readded['session_id'],old_session)
  body=self.body('next')
  with self.assertRaises(Conflict):save(self.app,ACTOR,body)
  body['confirm_bot_change']=True
  body['scopes'][0]['enabled']=True
  with self.assertRaises(Conflict):save(self.app,ACTOR,body)
  body['scopes'][0]['enabled']=False;save(self.app,ACTOR,body)
  self.assertTrue(all(r['readonly'] and not r['enabled'] for r in catalog(self.app)['scopes'] if r['bot_id']=='b'))
  with self.assertRaises(PermissionError):writable(self.app,'b')
  self.assertFalse(self.app.config.get()['napcat']['enabled']);self.assertFalse(self.app.config.get()['bridge']['enabled'])
 def test_prepared_batch_recovers_after_config_write_failure(self):
  body=self.body(rows=[scope(),scope('p','private')]);body['master_accounts']=['master','second']
  with patch.object(self.app.config,'_write',side_effect=OSError('injected disk failure')),self.assertRaises(OSError):save(self.app,ACTOR,body)
  with self.assertRaises(Conflict):save(self.app,ACTOR,self.body())
  self.app.close();self.app=Application(self.tmp.name);self.addCleanup(self.app.close)
  current=catalog(self.app);self.assertEqual(current['bot_id'],'b');self.assertEqual(len(current['scopes']),2)
  self.assertEqual(current['master_accounts'],['master','second']);self.assertFalse(self.app.config.get()['enabled'])
 def test_admin_self_lockout_and_duplicate_scopes_rejected(self):
  body=self.body();body['master_accounts']=['other']
  with self.assertRaises(Conflict):save(self.app,ACTOR,body)
  body=self.body(rows=[scope(),scope()])
  with self.assertRaises(ValueError):save(self.app,ACTOR,body)
  self.assertFalse(catalog(self.app)['scopes'])

class MigrationTestFlow(unittest.TestCase):
 def test_schema9_memory_visible_with_disabled_scopes_and_new_accounts(self):
  with tempfile.TemporaryDirectory() as tmp:
   source=Path(tmp)/'source.sqlite';target=Path(tmp)/'ready'
   with sqlite3.connect(source) as c:
    c.executescript(Path('tests/v4/schema9.sql').read_text());c.execute("INSERT INTO schema_meta VALUES('schema_version','9')")
    c.execute("INSERT INTO knowledge_memories VALUES('b','group','g',1,'now')")
    columns={r[1] for r in c.execute('PRAGMA table_info(knowledge_entries)')}
    value=dict(bot_id='b',scope_type='group',scope_id='g',entry_id='k',category='term_definition',text='合成迁移召回关键词',basis='definition',source_event_refs_json='[]',source_message_ids_json='[]',keywords_json='[]',status='active',created_at='now',updated_at='now')
    value={k:v for k,v in value.items() if k in columns};c.execute(f'INSERT INTO knowledge_entries({",".join(value)}) VALUES({",".join("?" for _ in value)})',tuple(value.values()))
   original=source.read_bytes();report=prepare(source,target,'olivos')
   self.assertEqual(source.read_bytes(),original);self.assertEqual(report['lexical_queries_with_hits'],1);self.assertEqual(report['network_requests'],0)
   app=Application(target)
   try:
    self.assertFalse(app.config.get()['enabled']);self.assertEqual(catalog(app)['bot_id'],'b')
    row=catalog(app)['scopes'][0];self.assertFalse(row['enabled']);self.assertTrue(row['silent'])
    self.assertEqual(app.memory.read(('b','group','g'),'knowledge','scope')['entries'][0]['text'],'合成迁移召回关键词')
    plan=app.recall.plan(row['session_id'],1,dict(text='合成迁移召回关键词'))
    self.assertTrue(any(d['kind']=='knowledge' and d['id']=='k' for d in plan['add']))
    self.assertIsNone(app.dsh)
    with self.assertRaises(ValueError):check(target)
    with app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM admin_accounts').fetchone()[0],0)
   finally:app.close()
   with self.assertRaises(ValueError):prepare(source,target,'olivos')
   self.assertEqual(check(target)['lexical_queries_with_hits'],1)
