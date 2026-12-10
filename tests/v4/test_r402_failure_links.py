"""R402-1: explicit failure links, durable isolation, atomic failure publication."""
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from DeepSeekRP.tests.v4 import test_p3 as fixtures
from DeepSeekRP.personaweaver.storage import Conflict


class FailureLinkTests(unittest.TestCase):
    setUp=fixtures.JobTests.setUp
    bind=fixtures.JobTests.bind
    tool=fixtures.JobTests.tool

    def args(self,kind,label,valid=True):
        value=dict(summary=label,period_start='2026-01-01',period_end='2026-01-01',participants=['p' if valid else 'unauthorized']) if kind=='event' else dict(text=label if valid else label+'[人物:unauthorized]',category='term_definition',basis='definition')
        return dict(action='create',value=value)

    def failed(self,kind,label,operation=None,**extra):
        with self.assertRaises(ValueError) as caught:
            self.tool('apply_'+kind+'_memory',dict(self.args(kind,label,False),**extra),operation or label)
        self.assertRegex(caught.exception.failure_id,r'^mwf_[0-9a-f]{64}$')
        return caught.exception.failure_id

    def unresolved(self):
        with self.app.db.transaction(read_only=True) as c:
            return {r[0] for r in c.execute('SELECT target FROM memory_write_attempts WHERE resolved=0')}

    def isolation(self,kind):
        self.bind('all' if kind=='event' else kind)
        a=self.failed(kind,'A');c=self.failed(kind,'C')
        method='apply_'+kind+'_memory';b=self.args(kind,'completely different B')
        receipt=self.tool(method,b,'B')
        self.assertEqual(self.tool(method,b,'B'),receipt)
        self.assertEqual(self.unresolved(),{a,c})
        with self.assertRaisesRegex(Conflict,'unresolved_write_failure'):self.tool('complete_memory_stage',dict(outcome='committed'),'premature')
        corrected=dict(self.args(kind,'A'),corrects_failures=[a])
        fixed=self.tool(method,corrected,'A-fixed-new-call')
        self.assertEqual(self.unresolved(),{c})
        self.assertEqual(self.tool(method,corrected,'A-fixed-new-call'),fixed)
        self.assertEqual(self.unresolved(),{c})
        with self.assertRaisesRegex(Conflict,'unresolved_write_failure'):self.tool('complete_memory_stage',dict(outcome='committed'),'premature2')
        # Failed correction resolves neither the original C nor its new failed attempt.
        cf=self.failed(kind,'C','C-bad-correction',corrects_failures=[c])
        self.assertEqual(self.unresolved(),{c,cf})
        self.tool(method,dict(self.args(kind,'C'),corrects_failures=[c,cf]),'C-fixed-new-call')
        self.assertEqual(self.unresolved(),set())
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='committed'),'finish')['commits'],3)

    def test_event_A_failure_B_success_does_not_resolve_A(self):self.isolation('event')
    def test_knowledge_A_failure_B_success_does_not_resolve_A(self):self.isolation('knowledge')

    def test_unknown_foreign_stage_and_resolved_references_are_rejected(self):
        self.bind();a=self.failed('event','A')
        # A token from another stage cannot authorize a knowledge correction.
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET phase='knowledge' WHERE operation_id='job'")
        args=dict(self.args('knowledge','K'),corrects_failures=[a])
        with self.assertRaisesRegex(Conflict,'invalid_correction_reference'):self.tool('apply_knowledge_memory',args,'wrong-stage')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET phase='event' WHERE operation_id='job'")
        foreign='mwf_'+'f'*64
        with self.app.db.transaction() as c:c.execute("INSERT INTO memory_write_attempts(job_id,phase,operation_id,method,target,error,resolved,created_at) VALUES('other-job','event','other-call','apply_event_memory',?,'invalid_memory_arguments',0,'synthetic')",(foreign,))
        for token in ['mwf_'+'0'*64,foreign]:
            with self.assertRaisesRegex(Conflict,'invalid_correction_reference'):self.tool('apply_event_memory',dict(self.args('event','A'),corrects_failures=[token]),'forged')
        self.tool('apply_event_memory',dict(self.args('event','A'),corrects_failures=[a]),'fixed')
        with self.assertRaisesRegex(Conflict,'invalid_correction_reference'):self.tool('apply_event_memory',dict(self.args('event','new'),corrects_failures=[a]),'resolved-token')
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],1)

    def test_cold_restart_keeps_failure_link_and_allows_new_call_correction(self):
        self.bind();a=self.failed('event','A')
        self.tool('apply_event_memory',self.args('event','B'),'B')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET status='failed' WHERE operation_id='job'")
        root=self.tmp.name;self.app.close()
        from DeepSeekRP.personaweaver.runtime import Application
        self.app=Application(root);self.addCleanup(self.app.close);self.jobs=self.app.jobs
        self.jobs.retry('job')
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET status='running' WHERE operation_id='job'")
        with self.assertRaisesRegex(Conflict,'unresolved_write_failure'):self.tool('complete_memory_stage',dict(outcome='committed'),'cold-complete')
        self.assertIn(a,self.unresolved())
        self.tool('apply_event_memory',dict(self.args('event','A'),corrects_failures=[a]),'cold-fixed')
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='committed'),'complete')['commits'],2)

    def test_legacy_unresolved_attempt_gets_usable_individual_id(self):
        self.bind();self.failed('event','legacy')
        with self.app.db.transaction() as c:c.execute("UPDATE memory_write_attempts SET target='create' WHERE resolved=0")
        with self.assertRaisesRegex(Conflict,'unresolved_write_failure') as caught:self.tool('complete_memory_stage',dict(outcome='no_change'),'legacy-complete')
        ids=caught.exception.failure_ids;self.assertEqual(len(ids),1)
        self.tool('apply_event_memory',dict(self.args('event','legacy'),corrects_failures=ids),'legacy-fixed')
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='committed'),'legacy-finish')['commits'],1)

    def test_corrected_commit_and_resolution_roll_back_together(self):
        self.bind();a=self.failed('event','A')
        args=dict(self.args('event','A'),corrects_failures=[a])
        with patch.object(self.jobs,'_attempt',side_effect=RuntimeError('synthetic ledger crash')):
            with self.assertRaisesRegex(RuntimeError,'synthetic ledger crash'):self.tool('apply_event_memory',args,'fixed')
        self.assertEqual(self.unresolved(),{a})
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],0)
        self.assertEqual(self.app.memory.list(self.key,'event'),[])
        self.tool('apply_event_memory',args,'fixed')
        self.assertEqual(self.tool('complete_memory_stage',dict(outcome='committed'),'finish')['commits'],1)

    def test_concurrent_complete_cannot_overtake_failure_ledger(self):
        self.bind();self.tool('apply_event_memory',self.args('event','B'),'B')
        entered=threading.Event();release=threading.Event();completing=threading.Event()
        attempt=self.jobs._attempt
        def pause(*args):
            if args[-1]:
                entered.set()
                if not release.wait(3):raise AssertionError('failure ledger barrier timeout')
            return attempt(*args)
        def complete():
            completing.set()
            return self.tool('complete_memory_stage',dict(outcome='committed'),'racing-complete')
        with patch.object(self.jobs,'_attempt',side_effect=pause),ThreadPoolExecutor(max_workers=2) as pool:
            failed=pool.submit(self.failed,'event','A')
            try:
                self.assertTrue(entered.wait(3));finished=pool.submit(complete);self.assertTrue(completing.wait(3))
                self.assertFalse(finished.done())
            finally:release.set()
            failure_id=failed.result(timeout=5)
            with self.assertRaisesRegex(Conflict,'unresolved_write_failure'):finished.result(timeout=5)
        self.assertIn(failure_id,self.unresolved())
