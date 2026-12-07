from DeepSeekRP.tests.v4.memory_fixtures import delete_fixture
"""P2 repository/ledger contracts, synthetic data only."""
import json
from pathlib import Path
import tempfile
import unittest
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.recall import retrieve
from DeepSeekRP.personaweaver.storage import Conflict


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.app=Application(self.tmp.name)
        self.addCleanup(self.tmp.cleanup);self.addCleanup(self.app.close)
        self.scope=('bot','group','g');self.session=self.app.control.configure_scope(*self.scope,'test',True)['session_id']
        self.seq=0;self.node=0

    def event(self, revision=0, summary='部署向导', target='event'):
        return self.app.memory.apply(self.scope,'event',target,revision,dict(summary=summary,period_start='2026-01-01',period_end='2026-01-02'),f'{target}-{revision}')

    def profile(self, revision=0):
        return self.app.memory.apply(self.scope,'profile','person',revision,dict(entries=[dict(entry_id='p',category='preference',text=f'画像 {revision}',basis='self_report')]),f'p-{revision}')

    def apply_plan(self, plan):
        nodes={}
        for item in plan['add']:
            self.node+=1;nodes[item['instance']]=self.node
        self.app.recall.commit(plan,dict(nodes=nodes))
        return plan

    def plan(self,text='部署向导',person='person',metrics=None,timer=False):
        if not timer:self.seq+=1
        return self.apply_plan(self.app.recall.plan(self.session,self.seq,dict(text=text,sender_id=person),metrics,timer))

    def test_retained_fixture_quality_and_scope_time_isolation(self):
        fixture=json.loads((Path(__file__).parents[1]/'fixtures/v35_recall.json').read_text())
        for doc in fixture['documents']:
            self.app.memory.apply(('bot','group',doc['scope']),'event',doc['id'],0,dict(summary=doc['summary'],keywords=[doc['keyword']],period_start=doc['start'],period_end=doc['end']),doc['id'])
        for case in fixture['cases']:
            with self.subTest(case=case['name']),self.app.db.transaction() as c:
                hits=retrieve(c,('bot','group',case['scope']),case['query'],1,case.get('time_range'))
                self.assertEqual([d['id'] for d in hits],case['expected'])
        with self.app.db.transaction() as c:
            self.assertEqual(retrieve(c,('other','group','A'),'部署向导'),[])
        print('P2 lexical fixture: 44 cases, top-1 exact and empty/isolation assertions passed')

    def test_first_speaker_absent_present_updated_not_mention_or_distance(self):
        first=self.plan(person='person');self.assertEqual(first['add'],[])
        self.profile()
        plan=self.plan(person='other');self.assertEqual([a['id'] for a in plan['add']],['person'])
        self.assertEqual(self.plan(metrics={'nodes':[{'seq':1,'tokens':1},{'seq':2,'tokens':100000}]})['add'],[])
        self.profile(1)
        changed=self.plan();self.assertEqual(changed['retire'][0]['reason'],'updated');self.assertEqual(changed['add'][0]['revision'],2)
        new=self.app.control.configure_scope('bot','group','other','test',True)['session_id']
        self.assertEqual(self.app.recall.plan(new,1,dict(sender_id='else',mentions=['person']))['add'],[])

    def test_effective_version_dedupe_distance_uses_load_not_last_hit(self):
        self.event();self.profile()
        first=self.plan();self.assertEqual(len(first['add']),2)
        self.assertEqual(self.plan()['add'],[])
        refreshed=self.plan(metrics={'nodes':[{'seq':1,'tokens':1},{'seq':2,'tokens':1},{'seq':3,'tokens':10000}]})
        self.assertEqual([(x['kind'],x['id']) for x in refreshed['add']],[('event','event')])
        self.assertEqual(refreshed['retire'][0]['reason'],'distance')

    def test_pending_plan_restart_concurrent_delete_never_finally_active(self):
        self.event();plan=self.app.recall.plan(self.session,1,dict(text='部署向导',sender_id='person'))
        self.assertEqual(self.app.recall.plan(self.session,2,dict(text='new')),plan)
        delete_fixture(self.app.memory,self.scope,'event','event',1,'delete')
        self.apply_plan(plan)
        with self.assertRaises(Conflict):self.app.recall.check(self.session)
        latest=self.plan();self.assertEqual(latest['add'],[]);self.assertEqual(latest['retire'][0]['reason'],'deleted')
        self.app.close();self.app=Application(self.tmp.name);self.addCleanup(self.app.close)
        self.assertEqual(self.plan()['add'],[]);self.app.recall.check(self.session)

    def test_knowledge_scope_revision_does_not_reload_unchanged_entry(self):
        entry=dict(entry_id='k',category='term_definition',text='部署向导',basis='definition')
        self.app.memory.apply(self.scope,'knowledge','scope',0,dict(entries=[entry]),'k1')
        self.assertEqual(len(self.plan()['add']),1)
        self.app.memory.apply(self.scope,'knowledge','scope',1,dict(entries=[entry,dict(entry,entry_id='k2',text='other')]),'k2')
        self.assertEqual(self.plan()['add'],[])
        delete_fixture(self.app.memory,self.scope,'knowledge','scope',2,'k3')
        self.assertEqual(self.plan()['retire'][0]['reason'],'deleted')

    def test_n_and_timer_counters_separate_and_seen_profiles_independent(self):
        cfg=self.app.config.snapshot();cfg['value']['recall'].update(every_messages=3,interval_seconds=10)
        self.app.config.update(cfg['value'],cfg['revision']);self.event();self.profile()
        first=self.plan();self.assertEqual([a['kind'] for a in first['add']],['profile'])
        self.assertEqual(self.plan()['state']['recall_count'],0)
        third=self.plan();self.assertEqual(third['state']['recall_count'],1);self.assertEqual(third['state']['wake_count'],3)
        with self.app.db.transaction() as c:c.execute('UPDATE recall_epochs SET last_recall_time=0')
        timed=self.plan(timer=True);self.assertEqual(timed['state']['wake_count'],3);self.assertEqual(timed['state']['recall_count'],2)

    def test_profile_delete_legacy_outbox_and_context_reset_retains_event(self):
        from DeepSeekRP.personaweaver.admin_memory import maintain
        self.profile();self.event()
        with self.app.db.transaction() as c:
            c.execute("INSERT INTO person_memories_long_term VALUES('bot','group','g','person','Name','[]','legacy paragraph',NULL,'time','','complete')")
        self.plan()
        delete_fixture(self.app.memory,self.scope,'profile','person',1,'profile-delete')
        changed=self.plan();self.assertIn('person',[r['memory'] for r in changed['retire']]);self.assertNotIn('person',[r['id'] for r in changed['add']])
        maintain(self.app,dict(action='clear_context',bot_id='bot',scope_type='group',scope_id='g',expected_generation=1))
        with self.assertRaises(Conflict):self.app.recall.check(self.session)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM event_memories').fetchone()[0],1)
        self.session=self.app.control.scope(self.app.control.status()['scopes'][0]['scope'])['session_id']
        self.assertEqual([x['kind'] for x in self.plan()['add']],['event'])

    def test_p1_config_additive_defaults_preserves_fields(self):
        from DeepSeekRP.personaweaver.config import ConfigService, DEFAULT
        value=self.app.config.get();value.pop('recall');value['persona']='preserved persona'
        path=Path(self.tmp.name)/'old-config.json';path.write_text(json.dumps(value))
        service=ConfigService(path);cfg=service.get()
        self.assertEqual(service.legacy_persona,value.pop('persona'))
        self.assertEqual(cfg['recall'],DEFAULT['recall']);cfg.pop('recall');self.assertEqual(cfg,value)

    def test_refresh_failure_has_bounded_automatic_retry_and_new_input_recovery(self):
        from unittest.mock import patch
        self.event();self.plan();self.event(1,'部署向导 changed')
        with patch.object(self.app,'_ensure_dsh',side_effect=RuntimeError('injected')):
            for _ in range(3):self.app._refresh(self.session)
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM recall_failures').fetchone();self.assertEqual(row['attempts'],3);self.assertEqual(row['error'],'uncertain_reconcile_required')
        cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
        self.app.stopped.set();self.app.scheduler.join();self.app.stopped.clear()
        with patch.object(self.app.stopped,'wait',side_effect=[False,True]),patch.object(self.app.pool,'submit') as submit:
            self.app._schedule();submit.assert_not_called()
        from unittest.mock import Mock
        dsh=Mock()
        dsh.request.side_effect=lambda method,**kw: {'measurement':{'nodes':[]}} if method=='context' else {'nodes':{item['instance']:99 for item in kw['plan']['add']}}
        self.app.recall.synchronize(dsh,self.session,2,dict(text='部署向导',sender_id='person'))
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM recall_failures').fetchone()[0],0)

    def test_p1_pending_configuration_switch_survives_additive_upgrade(self):
        from DeepSeekRP.personaweaver.storage import fingerprint, encode
        value=self.app.config.get();value.pop('recall');target=dict(value,persona='pending P1 target')
        self.app.config.path.write_text(encode(value))
        with self.app.db.transaction() as c:c.execute('INSERT INTO configuration_switches VALUES(?,?,?,?,?)',('old-switch',fingerprint(value),encode(target),'prepared','test'))
        self.app.close();self.app=Application(self.tmp.name);self.addCleanup(self.app.close)
        self.assertTrue(any(x['original_text']=='pending P1 target' for x in self.app.personas.legacy()))
        self.assertNotIn('persona',self.app.config.get())
        self.assertEqual(self.app.config.get()['recall']['every_messages'],1)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT status FROM configuration_switches').fetchone()[0],'complete')
