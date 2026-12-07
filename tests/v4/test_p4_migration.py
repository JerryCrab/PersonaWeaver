"""Explicit synthetic schema11 copy: all original columns checked, no in-place upgrade."""
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from DeepSeekRP.scripts.verify_migration import verify
from DeepSeekRP.personaweaver.migrate import migrate
from DeepSeekRP.personaweaver.storage import Database

class MigrationTests(unittest.TestCase):
    def test_schema11_exact_content_history_and_control_retirement(self):
        with tempfile.TemporaryDirectory() as root:
            source=Path(root)/'old.sqlite'
            with sqlite3.connect(source) as c:
                c.executescript(Path('tests/v4/schema11.sql').read_text())
                c.execute("INSERT INTO schema_meta VALUES('schema_version','11')")
                c.execute("INSERT INTO scopes(scope,bot_id,platform,scope_type,scope_id,session_id,adapter,enabled) VALUES('s','b','qq','group','g','old','test',1)")
                c.execute("INSERT INTO inputs(scope,message_id,payload,policy,status,created_at) VALUES('s','m','{}','require','queued','now')")
                c.execute("INSERT INTO obligations(scope,message_id,status) VALUES('s','m','pending')")
                c.execute("INSERT INTO person_profiles VALUES('b','group','g','p','合成人物',4,'now')")
                c.execute("INSERT INTO event_versions VALUES('b','group','g','archived-event',4,'event',?, 'now')",('{"summary":"合成历史原文","entries":[]}',))
                c.execute("INSERT INTO event_memories(bot_id,scope_type,scope_id,period_start,period_end,participants_json,keywords_json,summary,entries_json,extraction_status,created_at,updated_at,event_id,revision) VALUES('b','group','g','2026-01-01','2026-01-02','[]','[]','合成事件正文','[]','complete','now','now','event-id',7)")
                c.execute("INSERT INTO knowledge_memories VALUES('b','group','g',8,'now')")
                c.execute("INSERT INTO knowledge_entries VALUES('b','group','g','knowledge-id','term_definition','合成知识正文','definition','[]','active','now','now')")
                c.execute("INSERT INTO profile_entries VALUES('b','group','g','profile-id','p','preference','合成画像正文','self_report','active',1,'now','now')")
                c.execute("INSERT INTO person_memories_long_term VALUES('b','group','g','p','合成人物','[]','旧段落原文','now','now','','complete')")
            old=hashlib.sha256(source.read_bytes()).hexdigest()
            result=verify(source);self.assertEqual(result['destination_schema'],12)
            self.assertTrue(result['all_preserved_columns_verified'])
            destination=Path(root)/'new.sqlite';migrate(source,destination)
            with Database(destination).transaction(read_only=True) as c:
                self.assertEqual(c.execute('SELECT revision FROM person_profiles').fetchone()[0],4)
                self.assertEqual(c.execute('SELECT status FROM inputs').fetchone()[0],'failed')
                self.assertEqual(c.execute('SELECT status FROM obligations').fetchone()[0],'forbidden')
                self.assertEqual(c.execute('SELECT count(*) FROM epoch_blocks').fetchone()[0],1)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),old)
