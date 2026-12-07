from DeepSeekRP.tests.v4.memory_fixtures import delete_fixture
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from DeepSeekRP.personaweaver.storage import Database, Conflict
from DeepSeekRP.personaweaver.memory import MemoryRepository
from DeepSeekRP.personaweaver.control import ControlRepository
from DeepSeekRP.personaweaver.migrate import migrate


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db=Database(Path(self.tmp.name)/'new.db'); self.memory=MemoryRepository(self.db)
        self.scope=('bot','group','group')

    def test_entries_cas_scope_and_idempotency(self):
        value={'entries':[{'entry_id':'k','category':'term_definition','text':'term','basis':'definition'}]}
        result=self.memory.apply(self.scope,'knowledge','scope',0,value,'op')
        self.assertEqual(result,self.memory.apply(self.scope,'knowledge','scope',0,value,'op'))
        with self.assertRaises(Conflict):self.memory.apply(self.scope,'knowledge','scope',0,value,'op2')
        with self.assertRaises(Conflict):self.memory.apply(('other','group','group'),'knowledge','scope',0,value,'op3')
        self.assertEqual(self.memory.read(self.scope,'knowledge','scope')['revision'],1)
        with self.db.transaction() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM memory_changes').fetchone()[0],1)
        with self.assertRaises(ValueError):self.memory.apply(self.scope,'knowledge','scope',1,{'source_message_ids':['1']},'bad')

    def test_event_versions_and_conflicts(self):
        value={'period_start':'2026-01-01','period_end':'2026-01-02','summary':'content','entries':[{'text':'detail','participants':['person']}]}
        self.memory.apply(self.scope,'event','event',0,value,'event1')
        self.memory.apply(self.scope,'event','event',1,{**value,'summary':'updated'},'event2')
        with self.db.transaction() as c:
            rows=c.execute('SELECT snapshot_json FROM event_versions ORDER BY revision').fetchall()
            self.assertEqual([json.loads(r[0])['summary'] for r in rows],['content','updated'])

    def test_control_dedupe_forbid_unknown(self):
        repo=ControlRepository(self.db)
        scope=repo.configure_scope('bot','group','group','test',True)
        message=dict(bot_id='bot',scope_type='group',scope_id='group',sender_id='person',message_id='m',segments=[],mentions=['bot'])
        self.assertEqual(repo.accept(message,'test')['seq'],repo.accept(message,'test')['seq'])
        with self.assertRaises(PermissionError):repo.accept({**message,'message_id':'x'},'napcat')
        args={'text':'one','responding_to_ids':['m']}
        _,fresh=repo.prepare_delivery(scope['session_id'],'delivery',args);self.assertTrue(fresh)
        repo.recover()
        previous,fresh=repo.prepare_delivery(scope['session_id'],'delivery',args)
        self.assertFalse(fresh);self.assertEqual(previous['status'],'unknown')
        repo.configure_scope('bot','group','group','test',True,True)
        with self.assertRaises(PermissionError):repo.prepare_delivery(scope['session_id'],'new',args)

    def test_migration_preserves_and_cleans(self):
        # 离线 schema 9 fixture 来自封存 DDL，不导入在线旧 Runtime。
        source=Path(self.tmp.name)/'old.db'
        c=sqlite3.connect(source)
        c.executescript(Path(__file__).with_name('schema9.sql').read_text())
        c.execute("INSERT INTO schema_meta VALUES('schema_version','9')")
        c.execute("INSERT INTO knowledge_memories VALUES('bot','group','group',7,'time')")
        c.execute("INSERT INTO knowledge_entries VALUES('bot','group','group','old-k','term_definition','preserved','definition','[]','[123]','[]','active','time','time')")
        snapshot={'entries_json':json.dumps([{'text':'retained entry','source_refs':[{'kind':'observed','id':'123','revision':1}]}]),'summary':'version content','entry':{'source_message_ids':[123],'text':'nested retained'},'message_id':'runtime-id'}
        c.execute("INSERT INTO event_memories_long_term(bot_id,scope_type,scope_id,period_start,period_end,participants_json,keywords_json,summary,entries_json,extraction_status,created_at,updated_at,event_id,revision,source_refs_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ('bot','group','group','start','end','[]','[]','current event',json.dumps([{'text':'retained detail','source_refs':[{'id':123}]}]),'complete','time','time','e',4,'[{"id":123}]'))
        c.execute('INSERT INTO event_versions VALUES(?,?,?,?,?,?,?,?)',('bot','group','group','e',4,'long',json.dumps(snapshot),'time'))
        c.execute("INSERT INTO person_memories_long_term VALUES('bot','group','group','person','Name','[]','legacy paragraph','[]',NULL,'time','','complete')")
        c.execute("INSERT INTO maintenance_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", ('bot','group','group','legacy-job','memory_update','legacy-key',3,json.dumps({'operations':[{'id':'keep-id','revision':8,'text':'keep payload','source_refs':[{'id':123}]}]}),'queued',0,None,'time',''))
        c.execute("INSERT INTO person_profiles VALUES('bot','group','group','structured-person','Synthetic',11,'time')")
        c.execute("INSERT INTO event_memories_short_term(bot_id,scope_type,scope_id,period_start,period_end,participants_json,keywords_json,summary,entries_json,extraction_status,created_at,updated_at,event_id,revision,source_refs_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ('bot','group','group','start','end','[]','[]','short content','[]','complete','time','time','short-id',6,'[]'))
        c.commit();c.close()
        before=source.read_bytes();destination=Path(self.tmp.name)/'migrated.db'
        migrate(source,destination)
        self.assertEqual(source.read_bytes(),before)
        db=Database(destination)
        with db.transaction() as c:
            self.assertEqual(c.execute('SELECT revision FROM knowledge_memories').fetchone()[0],7)
            self.assertEqual(c.execute('SELECT text FROM knowledge_entries').fetchone()[0],'preserved')
            self.assertNotIn('source_message_ids_json',[r[1] for r in c.execute('PRAGMA table_info(knowledge_entries)')])
            value=json.loads(c.execute('SELECT snapshot_json FROM event_versions').fetchone()[0])
            self.assertEqual(json.loads(value['entries_json']),[{'text':'retained entry'}])
            event=dict(c.execute("SELECT * FROM event_memories WHERE event_id='e'").fetchone())
            self.assertEqual((event['event_id'],event['revision'],event['summary']),('e',4,'current event'))
            self.assertEqual(json.loads(event['entries_json']),[{'text':'retained detail'}])
            self.assertEqual(value['entry'],{'text':'nested retained'});self.assertEqual(value['message_id'],'runtime-id')
            self.assertEqual(c.execute('SELECT description FROM person_memories_long_term').fetchone()[0],'legacy paragraph')
            self.assertEqual(tuple(c.execute('SELECT person_id,revision FROM person_profiles').fetchone()),('structured-person',11))
            self.assertEqual(tuple(c.execute("SELECT event_id,revision,summary FROM event_memories WHERE event_id='short-id'").fetchone()),('short-id',6,'short content'))
            self.assertFalse(c.execute("SELECT name FROM sqlite_master WHERE name='memory_dependencies'").fetchone())
            archived=json.loads(c.execute("SELECT payload_json FROM migration_archives WHERE table_name='schema9:maintenance_jobs'").fetchone()[0])
            self.assertEqual(json.loads(archived['payload_json']),{'operations':[{'id':'keep-id','revision':8,'text':'keep payload'}]})
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],0)

        # Imported legacy event dates are preserved, and may be revoked without rewriting their content.
        memory=MemoryRepository(db);delete_fixture(memory,self.scope,'event','e',4,'retire-legacy')
        retired=memory.read(self.scope,'event','e')
        self.assertEqual((retired['period_start'],retired['period_end'],retired['memory_status']),('start','end','deleted'))

    def test_adapter_switch_preserves_memory_and_exclusive_ingress(self):
        repo=ControlRepository(self.db)
        old=repo.configure_scope(*self.scope,'napcat',True)
        self.memory.apply(self.scope,'knowledge','scope',0,{'entries':[{'entry_id':'k','category':'term_definition','text':'retained','basis':'definition'}]},'original')
        new=repo.configure_scope(*self.scope,'olivos',True)
        self.assertEqual((old['scope'],old['session_id']),(new['scope'],new['session_id']))
        self.assertEqual(self.memory.read(self.scope,'knowledge','scope')['entries'][0]['text'],'retained')
        message=dict(bot_id='bot',scope_type='group',scope_id='group',sender_id='person',message_id='m',segments=[])
        with self.assertRaises(PermissionError):repo.accept(message,'napcat')
        repo.accept(message,'olivos')
        with self.db.transaction() as c:self.assertEqual(c.execute('SELECT count(*) FROM knowledge_entries').fetchone()[0],1)

    def test_process_exit_after_accept_and_pending_send(self):
        import subprocess, sys, os
        code='''
import os,sys
from DeepSeekRP.personaweaver.storage import Database
from DeepSeekRP.personaweaver.control import ControlRepository
r=ControlRepository(Database(sys.argv[1]));s=r.configure_scope('bot','group','group','test',True)
r.accept(dict(bot_id='bot',scope_type='group',scope_id='group',sender_id='person',message_id='queued',segments=[],mentions=['bot']),'test')
r.accept(dict(bot_id='bot',scope_type='group',scope_id='group',sender_id='person',message_id='claimed',segments=[],mentions=['bot']),'test')
r.claim(s['scope'])
r.prepare_delivery(s['session_id'],'send-once',{'text':'one'})
os._exit(17)
'''
        result=subprocess.run([sys.executable,'-c',code,str(self.db.path)],env=os.environ.copy())
        self.assertEqual(result.returncode,17)
        repo=ControlRepository(self.db);repo.recover();status=repo.status()
        self.assertEqual({r['message_id']:r['status'] for r in status['inputs']},{'queued':'uncertain','claimed':'queued'})
        old,fresh=repo.prepare_delivery(status['scopes'][0]['session_id'],'send-once',{'text':'one'})
        self.assertFalse(fresh);self.assertEqual(old['status'],'unknown')
        self.assertEqual(repo.claim(status['scopes'][0]['scope'])['message_id'],'claimed')

    def test_crash_before_claim_preserves_require_obligation(self):
        repo=ControlRepository(self.db);scope=repo.configure_scope(*self.scope,'test',True)
        repo.accept(dict(bot_id='bot',scope_type='group',scope_id='group',sender_id='p',message_id='queued',segments=[],mentions=['bot']),'test')
        ControlRepository(Database(self.db.path)).recover()
        self.assertEqual(repo.status()['obligations'][0]['status'],'pending')
        self.assertEqual(repo.claim(scope['scope'])['policy'],'require')
