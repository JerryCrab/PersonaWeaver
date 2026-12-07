"""真实仓储上的阶段、CAS、删除屏障和幂等；无 Provider。"""
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.storage import Conflict, encode
from DeepSeekRP.personaweaver.config_switch import reset_scope
from DeepSeekRP.tests.v4.test_runtime import NODE


class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.row=self.app.control.configure_scope('b','group','g','test',True)
        self.key=('b','group','g');self.session=self.row['session_id']
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='m',text='human',segments=[]),'test')
        item=self.app.control.claim(self.row['scope']);self.app.control.finish(item['seq'],'complete')
        self.jobs=self.app.jobs

    def bind(self,kind='all'):
        args=dict(kind=kind,instruction='synthetic')
        if kind=='person':args['target_person_id']='p'
        self.jobs.request(self.session,args,'job',manual=True)
        job=self.jobs.get('job')
        with self.app.db.transaction() as c:
            c.execute("UPDATE jobs SET status='running',phase=? WHERE operation_id='job'",('event' if kind=='all' else 'profile' if kind=='person' else 'knowledge',))
            c.execute("UPDATE extraction_tasks SET snapshot_json=? WHERE job_id='job'",(encode({'people':['p'],'cursor':100}),))
        self.child=job['child_session']
        return job

    def tool(self,name,args,op='op'):
        return self.app.tool(self.child,name,args,op)

    def write(self,args,op='op'):
        from DeepSeekRP.personaweaver.memory_contract import external_operation
        return self.tool('apply_'+args['kind']+'_memory',external_operation(args),op)

    def test_request_real_id_idempotency_scope_identity_and_no_unsupported(self):
        args=dict(kind='person',instruction='称呼',target_person_id='p')
        first=self.jobs.request(self.session,args,'same');self.assertEqual(first,self.jobs.request(self.session,args,'same'))
        self.assertEqual(first['status'],'queued')
        with self.assertRaises(Conflict):self.jobs.request(self.session,{**args,'instruction':'different'},'same')
        with self.assertRaises(PermissionError):self.jobs.request(self.session,{**args,'target_person_id':'outsider'},'other')
        with self.assertRaises(ValueError):self.jobs.request(self.session,dict(kind='event',instruction='x'),'bad')

    def test_permissions_cas_receipt_loss_and_partial_completion(self):
        self.bind('knowledge')
        with self.assertRaises(PermissionError):self.app.tool(self.session,'complete_memory_stage',{'outcome':'no_change'},'main-stage')
        with self.assertRaises(Conflict):self.tool('complete_memory_stage',dict(outcome='committed'))
        fake=Mock();fake.process.poll.return_value=None
        with patch.object(self.app,'dsh',fake):
            self.jobs.run('job')
            fake.request.assert_not_called()
        args=dict(kind='knowledge',id='scope',expected_revision=0,value={'entries':[dict(entry_id='k',category='term_definition',text='term',basis='definition')]})
        with self.assertRaises(Conflict):self.write(args)
        self.tool('read_memory',dict(kind='knowledge',id='scope'))
        with self.assertRaises(PermissionError):self.app.tool(self.session,'apply_knowledge_memory',{},'main')
        with self.assertRaises(PermissionError):self.tool('send_group_message',{'text':'bad'})
        with self.assertRaises(PermissionError):self.write({**args,'kind':'profile','id':'p'})
        first=self.write(args,'write');self.assertEqual(first,self.write(args,'write'))
        self.assertEqual(first['revision'],1)
        with self.assertRaises(Conflict):self.tool('complete_memory_stage',dict(outcome='no_change'))
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='committed'))['commits'],1)
        with self.assertRaises(PermissionError):self.write(args,'late')
        self.assertEqual(self.app.memory.read(self.key,'knowledge','scope')['revision'],1)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM memory_changes').fetchone()[0],1)

    def test_concurrent_admin_edit_requires_reread_and_no_event_dependency(self):
        self.bind('knowledge');self.tool('read_memory',dict(kind='knowledge',id='scope'))
        self.app.memory.apply(self.key,'knowledge','scope',0,{'entries':[]},'admin')
        args=dict(kind='knowledge',id='scope',expected_revision=0,value={'entries':[]})
        with self.assertRaises(Conflict):self.write(args)
        self.tool('read_memory',dict(kind='knowledge',id='scope'));args['expected_revision']=1
        self.assertEqual(self.write(args)['revision'],2)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM event_versions').fetchone()[0],0)

    def test_generation_clear_and_cross_scope_bot_denied(self):
        self.bind('person');self.tool('read_memory',dict(kind='profile',id='p'))
        args=dict(kind='profile',id='p',expected_revision=0,value={'entries':[]})
        with self.assertRaises(PermissionError):self.write({**args,'id':'outsider'})
        other=self.app.control.configure_scope('other','group','g','test',True)
        with self.assertRaises(PermissionError):self.app.tool(other['session_id'],'apply_profile_memory',{},'other')
        with self.app.db.transaction() as c:reset_scope(c,self.row['scope'],'clear')
        with self.assertRaises(PermissionError):self.write(args)
        with self.assertRaises(PermissionError):self.jobs.retry('job')

    def test_atomic_event_merge_and_no_change(self):
        self.bind()
        event=dict(summary='event',period_start='2026-01-01',period_end='2026-01-02')
        self.app.memory.apply(self.key,'event','a',0,event,'a')
        for kind,id in [('event','a'),('event','b')]:self.tool('read_memory',dict(kind=kind,id=id))
        args=dict(kind='event',id='b',expected_revision=0,value={**event,'action':'merge','sources':[dict(kind='event',id='a',expected_revision=1)]})
        self.assertEqual(self.write(args)['merged'][0]['revision'],2)
        self.assertEqual(self.app.memory.read(self.key,'event','a')['memory_status'],'deleted')
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='committed'))['status'],'complete')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET phase='profile' WHERE operation_id='job'")
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='no_change'))['outcome'],'no_change')

    def test_bounded_summaries_no_evidence_and_profile_domain_rules(self):
        self.bind('person')
        for i in range(23):self.app.memory.apply(self.key,'event',str(i),0,dict(summary='x'*500,period_start='2026-01-01',period_end='2026-01-02'),str(i))
        page=self.tool('read_memory',dict(kind='event'))
        self.assertEqual(len(page['memories']),20);self.assertEqual(page['next_offset'],20)
        self.assertEqual(len(page['memories'][0]['summary']),240)
        self.assertEqual(len(self.tool('read_memory',dict(kind='event',offset=20))['memories']),3)
        self.tool('read_memory',dict(kind='profile',id='p'))
        args=dict(kind='profile',id='p',expected_revision=0,value={'entries':[dict(entry_id='p',category='identity',text='valid',basis='self_report',source_message_ids=['m'])]})
        with self.assertRaises(ValueError):self.write(args)
        args['value']['entries'][0].pop('source_message_ids');args['value']['entries'][0]['basis']='assistant'
        with self.assertRaises(ValueError):self.write(args)

    def test_event_domain_validation_and_profile_deletion_marker(self):
        self.bind();self.tool('read_memory',dict(kind='event',id='e'))
        value=dict(summary='[人物:outsider] wrong',period_start='2026-01-01',period_end='2026-01-02')
        args=dict(kind='event',id='e',expected_revision=0,value=value)
        with self.assertRaises(ValueError):self.write(args)
        value['summary']='event';value['period_end']='2025-01-01'
        with self.assertRaises(ValueError):self.write(args)
        value['period_end']='2026-01-02';value['participants']=['foreign']
        with self.assertRaises(ValueError):self.write(args)
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET phase='profile' WHERE operation_id='job'")
        self.tool('read_memory',dict(kind='profile',id='p'))
        with self.app.db.transaction() as c:c.execute("INSERT INTO deletion_markers VALUES('b','group','g','profile','p',1,'synthetic')")
        with self.assertRaises(Conflict):self.write(dict(kind='profile',id='p',expected_revision=0,value={'entries':[]}))

    def test_t10_delete_requires_existing_and_preserves_entry_history(self):
        self.bind('knowledge');self.tool('read_memory',dict(kind='knowledge',id='scope'))
        with self.assertRaises(ValueError):self.write(dict(kind='knowledge',id='scope',expected_revision=0,value={'action':'delete'}),'missing')
        args=dict(kind='knowledge',id='scope',expected_revision=0,value={'entries':[dict(entry_id='k',category='term_definition',text='meaning',basis='definition')]})
        self.write(args,'create');self.tool('read_memory',dict(kind='knowledge',id='scope'))
        with self.assertRaises(ValueError):self.write({**args,'expected_revision':1,'value':{'entries':[]}},'drop-history')
        result=self.write(dict(kind='knowledge',id='scope',expected_revision=1,value={'action':'delete'}),'delete')
        self.assertEqual(result['revision'],2)
        value=self.app.memory.read(self.key,'knowledge','scope');self.assertEqual((value['entries'][0]['entry_id'],value['entries'][0]['status']),('k','revoked'))

    def test_split_python_denial_matrix_has_details_and_zero_write_effects(self):
        from DeepSeekRP.personaweaver.write_errors import WriteDenied
        self.bind()
        args=dict(id='p',expected_revision=0,value={'entries':[]})
        def denied(session,tool,reason,role,phase):
            with self.assertRaises(WriteDenied) as caught:self.app.tool(session,tool,args,'denied')
            self.assertEqual(caught.exception.detail['reason'],reason)
            self.assertEqual(caught.exception.detail['actual_role'],role);self.assertEqual(caught.exception.detail['actual_phase'],phase)
            with self.app.db.transaction(read_only=True) as c:
                for table in ('event_memories','person_profiles','knowledge_memories','memory_changes','extraction_commits'):
                    self.assertEqual(c.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        for kind in ('event','profile','knowledge'):denied(self.session,'apply_'+kind+'_memory','main_session_cannot_write','main','none')
        denied(self.child,'apply_knowledge_memory','phase_write_denied','extract','event')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET phase='profile'")
        denied(self.child,'apply_event_memory','phase_write_denied','extract','profile')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET phase='event'")
        denied(self.child,'apply_profile_memory','phase_write_denied','extract','event')
        with self.app.db.transaction() as c:c.execute("UPDATE extraction_stages SET status='complete' WHERE phase='event'")
        denied(self.child,'apply_event_memory','stage_closed','extract','event')
        with self.app.db.transaction() as c:
            c.execute("UPDATE extraction_stages SET status='pending'")
            c.execute('UPDATE scopes SET generation=generation+1')
        denied(self.child,'apply_event_memory','stale_job_binding','extract','event')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET status='cancelled'")
        denied(self.child,'apply_event_memory','inactive_extract_binding','extract','event')
        denied('missing-child','apply_event_memory','inactive_extract_binding','unbound','none')
        with self.assertRaises(PermissionError):self.app.tool(self.child,'apply_memory',{},'removed-alias')
