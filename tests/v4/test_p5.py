"""P5 持久模板、配置元数据和原生只读历史契约。"""
import copy
import json
import threading
import unittest
from unittest.mock import patch
from DeepSeekRP.tests.v4 import test_p3_runtime as p3
from DeepSeekRP.tests.v4.test_runtime import NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.storage import Conflict
from DeepSeekRP.personaweaver.history import view
from DeepSeekRP.personaweaver.config import DEFAULT, validate
from DeepSeekRP.personaweaver.settings import fields
from DeepSeekRP.personaweaver.prompts import DEFAULTS, initialize
from DeepSeekRP.personaweaver.storage import Database


class ProcessCrash(BaseException):
    """绕过业务 Exception 捕获，模拟进程在事务边界中断。"""


class P5Tests(p3.P3RuntimeTests):
    def _restart(self):
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)

    def _binding(self,owner):
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM prompt_bindings WHERE owner=?',(owner,)).fetchone()
            return dict(row) if row else None

    def _claim_crash(self,after_insert):
        self.message();job=self.request();owner='job:'+job
        self.app.prompts.save('extract_profile','P5_CURRENT_VERSION_2',1)
        freeze=self.app.prompts.freeze;calls=len(self.provider.calls)
        def crash(key,*args,**kwargs):
            if key==owner:
                if after_insert:freeze(key,*args,**kwargs)
                raise ProcessCrash()
            return freeze(key,*args,**kwargs)
        with patch.object(self.app.prompts,'freeze',side_effect=crash),self.assertRaises(ProcessCrash):
            self.app.jobs.run(job)
        self.assertEqual((self.app.jobs.get(job)['status'],self.app.jobs.get(job)['attempt']),('queued',0))
        self.assertIsNone(self._binding(owner));self.assertEqual(len(self.provider.calls),calls)
        self._restart()
        self.assertIsNone(self._binding(owner))
        self.assertEqual(self.app.prompts.current('extract_profile'),'P5_CURRENT_VERSION_2')
        self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.assertEqual(json.loads(self._binding(owner)['versions_json'])['extract_profile'],2)
        self.assertIn('P5_CURRENT_VERSION_2',json.dumps(self.provider.calls))

    def test_claim_crash_before_freeze_cold_first_use(self):
        self._claim_crash(False)

    def test_claim_crash_after_binding_insert_rolls_back(self):
        self._claim_crash(True)

    def test_p4_migration_once_preserves_used_templates_and_leaves_queue_unbound(self):
        self.message();old=self.request();queued='p4-queued'
        self.app.jobs.request(self.session,dict(kind='all',instruction='三阶段提取'),queued,manual=True)
        self.app.close()
        # P4 schema12 没有 P5 两张表和标记；保留真实会话及任务内容。
        with self.app.db.transaction() as c:
            c.execute("UPDATE jobs SET status='running' WHERE operation_id=?",(old,))
            c.execute('UPDATE extraction_tasks SET attempt=1 WHERE job_id=?',(old,))
            c.execute('DROP TABLE prompt_bindings');c.execute('DROP TABLE prompt_versions')
            c.execute("DELETE FROM schema_meta WHERE key IN ('administration_feature','p5_prompt_migration')")
        def migration_crash(c,**kwargs):
            initialize(c,**kwargs)
            raise ProcessCrash()
        with patch('DeepSeekRP.personaweaver.prompts.initialize',side_effect=migration_crash),self.assertRaises(ProcessCrash):
            Database(self.app.db.path)
        with self.app.db.transaction(read_only=True) as c:
            self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='prompt_versions'").fetchone())
            self.assertIsNone(c.execute("SELECT 1 FROM schema_meta WHERE key='p5_prompt_migration'").fetchone())
            self.assertEqual(c.execute('SELECT attempt FROM extraction_tasks WHERE job_id=?',(old,)).fetchone()[0],1)
        db=Database(self.app.db.path)
        # 单独打开 Database 就完成同事务迁移，不留 Application 初始化窗口。
        with db.transaction(read_only=True) as c:
            self.assertEqual(c.execute("SELECT value FROM schema_meta WHERE key='p5_prompt_migration'").fetchone()[0],'p4_defaults')
            self.assertEqual(json.loads(c.execute('SELECT texts_json FROM prompt_bindings WHERE owner=?',('job:'+old,)).fetchone()[0]),DEFAULTS)
        self._restart()
        self.app.prompts.save('extract_profile','P5_LATEST_AFTER_MIGRATION',1)
        self._restart()
        self.assertEqual(json.loads(self._binding('job:'+old)['texts_json']),DEFAULTS)
        self.assertIsNone(self._binding('job:'+queued))
        self.app.jobs.retry(old);self.app.jobs.run(old)
        self.assertEqual(self.app.jobs.get(old)['status'],'complete')
        self.assertNotIn('P5_LATEST_AFTER_MIGRATION',json.dumps(self.provider.calls))
        self.app.jobs.run(queued)
        self.assertEqual(self.app.jobs.get(queued)['status'],'complete')
        self.assertEqual(json.loads(self._binding('job:'+queued)['versions_json'])['extract_profile'],2)
        self.assertIn('P5_LATEST_AFTER_MIGRATION',json.dumps(self.provider.calls))

    def test_existing_p5_unbound_attempt_is_not_legacy_migration(self):
        self.message();job=self.request()
        self.app.prompts.save('extract_profile','P5_CURRENT_VERSION_2',1)
        # 精确表示修复前 P5 在 claim 提交后、freeze 之前崩溃的磁盘状态。
        with self.app.db.transaction() as c:
            c.execute("DELETE FROM schema_meta WHERE key='p5_prompt_migration'")
            c.execute("UPDATE jobs SET status='running' WHERE operation_id=?",(job,))
            c.execute('UPDATE extraction_tasks SET attempt=1 WHERE job_id=?',(job,))
        self._restart()
        self.assertEqual(self.app.jobs.get(job)['status'],'interrupted')
        self.assertIsNone(self._binding('job:'+job))
        self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        self.assertEqual(json.loads(self._binding('job:'+job)['texts_json'])['extract_profile'],'P5_CURRENT_VERSION_2')
        self.assertIn('P5_CURRENT_VERSION_2',json.dumps(self.provider.calls))

    def test_reminder_freeze_crash_rolls_back_counter_and_binding(self):
        item=self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='require',text='请回复',segments=[],mentions=['b']),'test')
        owner='reminder:'+str(item['seq']);freeze=self.app.prompts.freeze
        def crash(key,*args,**kwargs):
            result=freeze(key,*args,**kwargs)
            if key==owner:raise ProcessCrash()
            return result
        with patch.object(self.app.prompts,'freeze',side_effect=crash),self.assertRaises(ProcessCrash):
            self.app._drain(self.row['scope'])
        self.assertTrue(self.provider.calls)
        self.assertIsNone(self._binding(owner))
        self.assertEqual(self.app.control.status()['obligations'][0]['reminders'],0)
        calls=len(self.provider.calls);self._restart()
        self.app._drain(self.row['scope'])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'uncertain')
        self.assertEqual(len(self.provider.calls),calls)

    def test_prompt_cas_validation_epoch_and_restart(self):
        old=self.app.personas.freeze(self.session,'b')['rendered']
        self.app.prompts.save('context_protocol','新版产品规则',1)
        with self.assertRaises(Conflict):self.app.prompts.save('context_protocol','stale',1)
        with self.assertRaises(ValueError):self.app.prompts.save('summary','{{unsupported}}',1)
        self.assertEqual(self.app.personas.freeze(self.session,'b')['rendered'],old)
        self.assertIn('新版产品规则',self.app.personas.freeze('new-epoch','b',environment=self.row)['rendered'])
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.assertEqual(self.app.prompts.current('context_protocol'),'新版产品规则')
        self.assertEqual(self.app.personas.freeze(self.session,'b')['rendered'],old)

    def test_job_first_use_cross_stage_and_cold_retry_freeze(self):
        self.message();job=self.request()
        self.app.prompts.save('extract_profile','排队后首次使用版本。',1)
        self.provider.block_phase='event';self.provider.fail_phase='knowledge'
        worker=threading.Thread(target=self.app.jobs.run,args=(job,));worker.start()
        try:
            self.assertTrue(self.provider.child_started.wait(10))
            self.app.prompts.save('extract_profile','运行后不应漂移。',2)
            self.app.prompts.save('extract_knowledge','重试也不应漂移。',1)
        finally:self.provider.release.set();worker.join(35)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        wire=json.dumps(self.provider.calls,ensure_ascii=False)
        self.assertIn('排队后首次使用版本',wire);self.assertNotIn('运行后不应漂移',wire)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.provider.fail_phase=None;self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.assertNotIn('重试也不应漂移',json.dumps(self.provider.calls,ensure_ascii=False))
        self.assertEqual(self.app.prompts.freeze('new-job')['extract_knowledge'],'重试也不应漂移。')

    def test_native_history_stable_boundary_child_cold_scope_no_calls(self):
        self.message();job=self.request();self.app.jobs.run(job)
        query=dict(bot_id='b',scope_type='group',scope_id='g')
        catalog=view(self.app,query);child=self.app.jobs.get(job)['child_session']
        self.assertIn(child,[s['session_id'] for s in catalog['sessions']])
        calls=len(self.provider.calls)
        first=view(self.app,dict(query,session=self.session,limit='2'))
        self.assertEqual(first['status'],'ready');self.assertEqual(len(first['events']),2)
        self.assertEqual(first['context']['status'],'ready')
        active=self.app._ensure_dsh().request('context',session=self.session)['messages']
        projected=list(first['context']['items']);cursor=first['context']['next']
        while cursor is not None:
            part=view(self.app,dict(query,session=self.session,boundary=str(first['boundary']),context_offset=str(cursor),limit='2'))
            projected.extend(part['context']['items']);cursor=part['context']['next']
        self.assertEqual([x['message'] for x in projected],active)
        self.assertEqual(len(self.provider.calls),calls)
        boundary=first['boundary'];self.message('分页之间的新消息')
        seen=list(first['events']);offset=first['next']
        while offset is not None:
            page=view(self.app,dict(query,session=self.session,boundary=str(boundary),offset=str(offset),limit='20'))
            seen.extend(page['events']);offset=page['next']
        self.assertEqual(len(seen),boundary);self.assertEqual(len({e['seq'] for e in seen}),boundary)
        self.assertNotIn('分页之间的新消息',json.dumps(seen,ensure_ascii=False))
        with self.assertRaises(PermissionError):view(self.app,dict(query,session='other-scope-session'))
        calls=len(self.provider.calls);self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        result=view(self.app,dict(query,session=child,limit='100'))
        self.assertEqual(result['parent'],self.session);self.assertTrue(result['commits'])
        self.assertEqual(result['context']['status'],'ready')
        self.assertEqual(result['context']['consistency'],'no_live_session')
        self.assertEqual(len(self.provider.calls),calls);self.assertEqual(self.app.opened,set())

    def test_history_retired_content_and_active_child_are_read_only(self):
        value={'entries':[{'entry_id':'p1','category':'identity','text':'历史原文保留','basis':'self_report'}]}
        self.app.memory.apply(('b','group','g'),'profile','p',0,value,'old-memory')
        self.message()
        value['entries'][0]['text']='新的有效内容'
        self.app.memory.apply(('b','group','g'),'profile','p',1,value,'new-memory')
        self.app._refresh(self.session)
        query=dict(bot_id='b',scope_type='group',scope_id='g')
        calls=len(self.provider.calls)
        page=view(self.app,dict(query,session=self.session,limit='100'))
        self.assertIn('历史原文保留',json.dumps(page['events'],ensure_ascii=False))
        self.assertIn('新的有效内容',json.dumps(page['events'],ensure_ascii=False))
        effective=json.dumps(page['context']['items'],ensure_ascii=False)
        self.assertNotIn('历史原文保留',effective);self.assertIn('新的有效内容',effective)
        self.assertEqual(page['context']['consistency'],'live_matches_committed')
        self.assertEqual(len(self.provider.calls),calls)
        job=self.request();self.provider.block_phase='event'
        worker=threading.Thread(target=self.app.jobs.run,args=(job,));worker.start()
        try:
            self.assertTrue(self.provider.child_started.wait(10));calls=len(self.provider.calls)
            child=self.app.jobs.get(job)['child_session']
            result=view(self.app,dict(query,session=child,limit='2'))
            self.assertEqual(result['status'],'ready');self.assertTrue(worker.is_alive())
            self.assertEqual(len(self.provider.calls),calls)
        finally:self.provider.release.set();worker.join(35)
        self.assertFalse(worker.is_alive())

    def test_settings_complete_and_ranges(self):
        def paths(v,p=''):
            return {k2 for k,x in v.items() for k2 in (paths(x,p+k+'.') if isinstance(x,dict) else {p+k})}
        self.assertEqual({f['path'] for f in fields()},paths(DEFAULT))
        for item in fields():
            if not item['range']:continue
            cfg=copy.deepcopy(DEFAULT);target=cfg;parts=item['path'].split('.')
            for part in parts[:-1]:target=target[part]
            target[parts[-1]]=item['range'][1]+1
            with self.subTest(path=item['path']),self.assertRaises(ValueError):validate(cfg)
        with self.assertRaises(ValueError):validate({**copy.deepcopy(DEFAULT),'model':{**DEFAULT['model'],'protocol':'chat-completions'}})

for _name in dir(p3.P3RuntimeTests):
    if _name.startswith('test_'):setattr(P5Tests,_name,None)
