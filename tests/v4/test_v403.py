"""v403 atomic evolution/identity/permissions/recovery using synthetic temporary SQLite."""
import copy
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from DeepSeekRP.tests.v4 import test_p3 as fixtures
from DeepSeekRP.personaweaver import evolution, persona_history, assets
from DeepSeekRP.personaweaver.storage import Database, Conflict, encode
from DeepSeekRP.personaweaver.jobs import Jobs


class EvolutionTests(unittest.TestCase):
    setUp=fixtures.JobTests.setUp
    bind=fixtures.JobTests.bind

    def start(self):
        job=self.bind()
        self.app.personas.save('b',{**self.app.personas.get('b')['value'],'扩展文本':'完整材料','扩展列表':['保留']},1)
        with self.app.db.transaction() as c:
            evolution.prepare(self.app,c,job,'b',100)
            c.execute("UPDATE persona_evolutions SET status='running'")
            c.execute("UPDATE jobs SET phase='evolution' WHERE operation_id='job'")
        self.input=self.app.personas.get('b')['structure']
        self.revision=self.input['revision']
        return job

    def call(self,ops,operation='evo',revision=None):
        return self.app.tool(self.child,'apply_persona_evolution',dict(expected_revision=revision or self.revision,operations=ops),operation)

    def ident(self,category):return next(s['entries'][0]['id'] for s in self.input['sections'] if s['name']==category)

    def test_six_operations_identity_all_fields_and_replay(self):
        self.start();old=self.app.personas.freeze(self.session,'b');ops=[]
        for category in persona_history.EDITABLE:
            ops.extend([dict(action='modify',category=category,id=self.ident(category),text='稳定倾向 '+category),dict(action='add',category=category,text='新增 '+category)])
        result=self.call(ops);self.assertEqual(result['status'],'applied');self.assertEqual(sum(result['counts'].values()),6)
        self.assertEqual(len(result['new_ids']),3);self.assertEqual(result,self.call(ops))
        with self.assertRaises(Conflict):self.call([])
        self.assertEqual(self.call([],operation='again')['status'],'stage_closed')
        current=self.app.personas.get('b');self.assertEqual(current['revision'],3)
        self.assertEqual(current['value']['扩展列表'],['保留'])
        for category in persona_history.EDITABLE:self.assertEqual(next(s for s in current['structure']['sections'] if s['name']==category)['entries'][0]['id'],self.ident(category))
        self.assertEqual(self.app.personas.freeze(self.session,'b'),old)
        self.assertEqual(len(self.app.personas.versions('b')['versions']),3)

    def test_batch_validation_atomic_and_no_second_opportunity(self):
        self.start()
        good=dict(action='add',category='性格',text='稳定的新倾向')
        bads=[ [good]*3,[dict(good,category='姓名')],[dict(good,id='pe_fake')],
          [dict(action='modify',category='说话风格',id=self.ident('性格'),text='x')],
          [dict(action='delete',category='性格',id=self.ident('性格'))]*2,
          [dict(good,text='QQ:12345678 的个人偏好')], [dict(good,text='x'*1001)],
          [dict(action='delete',category='性格',id=self.ident('性格'),text='bad')]]
        for ops in bads:
            with self.subTest(ops=ops):
                with self.app.db.transaction() as c:c.execute("UPDATE persona_evolutions SET status='running',operation_id=NULL,fingerprint=NULL")
                self.assertEqual(self.call(ops)['status'],'rejected')
                self.assertEqual(self.app.personas.get('b')['revision'],2)
                self.assertEqual(self.call([good],operation='other')['status'],'stage_closed')
        s=copy.deepcopy(self.input);next(x for x in s['sections'] if x['name']=='性格')['entries']=[dict(id='pe_'+str(i).zfill(32),text='x') for i in range(50)]
        with self.assertRaises(ValueError):evolution.batch(s,dict(expected_revision=2,operations=[good]))

    def test_conflict_admin_save_and_permissions(self):
        self.start()
        with self.assertRaises(PermissionError):self.app.tool(self.session,'apply_persona_evolution',{},'main')
        with self.assertRaises(PermissionError):self.app.tool('unknown','apply_persona_evolution',{},'foreign')
        with self.assertRaises(PermissionError):self.app.tool(self.child,'read_memory',dict(kind='event',query='x'),'read')
        self.app.personas.save('b',self.app.personas.get('b')['value'],2)
        self.assertEqual(self.call([dict(action='add',category='性格',text='不应写入')])['status'],'conflict')
        self.assertEqual(self.app.personas.get('b')['revision'],3)

    def test_concurrent_independent_connections_only_one_commit(self):
        job=self.start()
        row=self.app.control.configure_scope('b','group','h','test',True)
        with self.app.db.transaction() as c:
            source=dict(c.execute("SELECT * FROM jobs WHERE operation_id='job'").fetchone());source.update(operation_id='job2',scope=row['scope'],session_id=row['session_id'],generation=row['generation'])
            c.execute('INSERT INTO jobs('+','.join(source)+') VALUES('+','.join('?' for _ in source)+')',tuple(source.values()))
            source=dict(c.execute("SELECT * FROM extraction_tasks WHERE job_id='job'").fetchone());source.update(job_id='job2',child_session='child2')
            c.execute('INSERT INTO extraction_tasks('+','.join(source)+') VALUES('+','.join('?' for _ in source)+')',tuple(source.values()))
            evolution.prepare(self.app,c,dict(operation_id='job2',child_session='child2'),'b',100)
            c.execute("UPDATE persona_evolutions SET status='running'")
        barrier=threading.Barrier(2)
        def apply(child):
            barrier.wait();return self.app.tool(child,'apply_persona_evolution',dict(expected_revision=2,operations=[dict(action='add',category='性格',text='独立并发')]),child)['status']
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(apply,[self.child,'child2']))
        self.assertEqual(sorted(results),['applied','conflict']);self.assertEqual(self.app.personas.get('b')['revision'],3)

    def test_transaction_failure_cold_recovery_and_receipt(self):
        self.start();ops=[dict(action='add',category='性格',text='atomic')]
        with self.app.db.transaction() as c:c.execute("CREATE TRIGGER fail_history BEFORE INSERT ON persona_structures WHEN NEW.revision=3 BEGIN SELECT RAISE(ABORT,'injected'); END")
        with self.assertRaises(Exception):self.call(ops)
        self.assertEqual(self.app.personas.get('b')['revision'],2)
        with self.app.db.transaction() as c:
            self.assertIsNone(c.execute('SELECT operation_id FROM persona_evolutions').fetchone()[0]);c.execute('DROP TRIGGER fail_history')
        Jobs(self.app)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT status FROM persona_evolutions').fetchone()[0],'interrupted')
        self.assertEqual(self.call(ops)['status'],'stage_closed')

    def test_rollback_migration_stable_ids_and_assets(self):
        self.start();before=self.app.personas.get('b')
        ops=[dict(action='delete',category='性格',id=self.ident('性格')),dict(action='add',category='性格',text='新条目')]
        result=self.call(ops);self.assertNotEqual(result['new_ids'][0]['id'],self.ident('性格'))
        preview=self.app.personas.rollback('b',2,3,True);self.assertTrue(preview['diff'])
        restored=self.app.personas.rollback('b',2,3);self.assertEqual(restored['revision'],4)
        self.assertEqual(restored['structure']['sections'],before['structure']['sections'])
        with self.assertRaises(Conflict):self.app.personas.rollback('b',2,3)
        package=assets.export(self.app,'b',['persona']);self.assertEqual(len(package['sections']['persona']['history']),4)
        body=dict(package=package,bot_id='b',sections=['persona']);body['preview']=assets.preview(self.app,body)['preview'];body['operation_id']='import'
        assets.apply(self.app,body);self.assertEqual(self.app.personas.get('b')['revision'],5)
        self.assertEqual(self.app.personas.get('b')['structure']['sections'],restored['structure']['sections'])
        with self.app.db.transaction() as c:c.execute('DELETE FROM persona_structures')
        Database(self.app.db.path)
        first=self.app.personas.get('b')['structure'];Database(self.app.db.path)
        self.assertEqual(first,self.app.personas.get('b')['structure'])

    def test_no_change_counts_and_frozen_input_prompt(self):
        job=self.start()
        self.app.prompts.save('persona_evolution','changed future only',1)
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM persona_evolutions').fetchone()
            self.assertEqual(json.loads(row['input_json']),self.input);self.assertEqual(row['cursor'],100)
            self.assertNotIn('changed future only',row['prompt_json'])
        result=self.call([]);self.assertEqual(result['status'],'no_change');self.assertEqual(self.app.personas.get('b')['revision'],2)

    def test_delete_readd_same_text_new_identity_and_cold_receipt(self):
        self.start();entry=next(s['entries'][0] for s in self.input['sections'] if s['name']=='说话风格')
        ops=[dict(action='delete',category='说话风格',id=entry['id']),dict(action='add',category='说话风格',text=entry['text'])]
        result=self.call(ops);self.assertEqual(result['status'],'applied')
        self.assertNotEqual(result['new_ids'][0]['id'],entry['id'])
        Database(self.app.db.path);Jobs(self.app)
        self.assertEqual(self.call(ops),result)
        with self.assertRaises(Conflict):self.call([])

    def test_failure_after_in_memory_operation_and_before_commit(self):
        from contextlib import contextmanager
        self.start();ops=[dict(action='add',category='性格',text='one'),dict(action='add',category='说话风格',text='two')]
        original=evolution.uuid.uuid4
        with patch.object(evolution.uuid,'uuid4',side_effect=[original(),RuntimeError('nth_operation')]):
            with self.assertRaises(RuntimeError):self.call(ops)
        self.assertEqual(self.app.personas.get('b')['revision'],2)
        transaction=self.app.db.transaction
        @contextmanager
        def crash(*args,**kwargs):
            with transaction(*args,**kwargs) as c:
                yield c
                raise RuntimeError('before_commit')
        with patch.object(self.app.db,'transaction',crash):
            with self.assertRaises(RuntimeError):self.call(ops)
        self.assertEqual(self.app.personas.get('b')['revision'],2)
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM persona_evolutions').fetchone();self.assertIsNone(row['operation_id']);self.assertEqual(row['status'],'running')
        self.assertEqual(self.call(ops)['status'],'applied')

    def test_editor_ids_reorder_delete_add_and_backup_all_versions(self):
        import sqlite3,tempfile
        self.start();old=self.app.personas.get('b');value=copy.deepcopy(old['value'])
        ids={s['name']:[e['id'] for e in s['entries']] for s in old['structure']['sections']}
        value['性格'].reverse();ids['性格'].reverse();value['性格'][0]='edited same identity'
        saved=self.app.personas.save('b',value,2,ids)
        self.assertEqual(next(s['entries'][0]['id'] for s in saved['structure']['sections'] if s['name']=='性格'),ids['性格'][0])
        with self.assertRaises(ValueError):self.app.personas.save('b',value,3,{**ids,'性格':['pe_unknown']*2})
        with tempfile.TemporaryDirectory() as directory:
            with sqlite3.connect(self.app.db.path) as source,sqlite3.connect(directory+'/backup.sqlite') as dest:source.backup(dest)
            from DeepSeekRP.personaweaver.persona import Personas
            restored=Personas(Database(directory+'/backup.sqlite'))
            self.assertEqual(restored.versions('b'),self.app.personas.versions('b'))
        self.assertEqual(self.call([])['status'],'conflict')

    def _assert_native_marker_rejected(self,action):
        self.start();before=self.app.personas.get('b')
        bad=dict(action=action,category='性格',text='对[人物:synthetic-member]的喜好非常熟悉')
        if action=='modify':bad['id']=self.ident('性格')
        ops=[dict(action='add',category='兴趣话题',text='合成的长期兴趣'),bad]
        result=self.call(ops)
        self.assertEqual(result,dict(status='rejected',reason='evolution_member_marker'))
        self.assertEqual(self.app.personas.get('b'),before)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM persona_versions WHERE bot_id='b'").fetchone()[0],2)
            self.assertEqual(c.execute("SELECT count(*) FROM persona_structures WHERE bot_id='b'").fetchone()[0],2)
            row=c.execute("SELECT * FROM persona_evolutions WHERE job_id='job'").fetchone()
            self.assertEqual(row['status'],'rejected');self.assertEqual(json.loads(row['proposal_json'])['operations'],ops)
            stage=c.execute("SELECT status,outcome FROM extraction_stages WHERE job_id='job' AND phase='evolution'").fetchone()
            self.assertEqual(tuple(stage),('complete','rejected'))
        self.assertEqual(self.call(ops),result)
        self.assertEqual(self.call([],operation='second-chance'),dict(status='stage_closed'))
        self.assertEqual(self.app.personas.get('b'),before)

    def test_native_person_marker_add_is_atomic_terminal_rejection(self):
        self._assert_native_marker_rejected('add')

    def test_native_person_marker_modify_is_atomic_terminal_rejection(self):
        self._assert_native_marker_rejected('modify')

    def test_person_marker_formats_across_editable_categories(self):
        self.start()
        for category in persona_history.EDITABLE:
            for action in ('add','modify'):
                for marker in ('[人物:synthetic-member]','[人物:synthetic-member','[人物：synthetic-member]','[person:synthetic-member]','[CQ:at,qq=synthetic-member]'):
                    with self.subTest(category=category,action=action,marker=marker):
                        op=dict(action=action,category=category,text='对'+marker+'的喜好非常熟悉')
                        if action=='modify':op['id']=self.ident(category)
                        with self.assertRaisesRegex(ValueError,'evolution_member_marker'):
                            evolution.batch(self.input,dict(expected_revision=2,operations=[op]))
        after,_,_=evolution.batch(self.input,dict(expected_revision=2,operations=[dict(action='add',category='性格',text='对人物塑造这一创作主题保持好奇')]))
        self.assertNotEqual(after,self.input)
