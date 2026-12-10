"""Production IPC/dsh through a LOCAL SYNTHETIC Responses server, no real model."""
import json
import re
import unittest
from DeepSeekRP.tests.v4 import test_p3_runtime as fixtures


class CorrectionWireTests(unittest.TestCase):
    setUp=fixtures.P3RuntimeTests.setUp
    message=fixtures.P3RuntimeTests.message
    request=fixtures.P3RuntimeTests.request

    def test_failure_id_reaches_model_and_explicit_cross_call_correction_completes(self):
        observed=[]
        def probe(body,task,position,name,args):
            if not task or task['phase']!='event':return name,args
            calls=[m for m in body['input'][position:] if m.get('type')=='function_call']
            outputs=[m['output'] for m in body['input'][position:] if m.get('type')=='function_call_output']
            step=len(calls)
            value=dict(summary='A',period_start='2026-01-01',period_end='2026-01-01',participants=['p'])
            if step==0:return 'apply_event_memory',dict(action='create',value={**value,'participants':['unauthorized']})
            if step==1:return 'apply_event_memory',dict(action='create',value={**value,'summary':'Unrelated B'})
            if step==2:return 'complete_memory_stage',dict(outcome='committed')
            if step==3:
                observed.extend(outputs)
                token=re.search(r'mwf_[a-f0-9]{64}',outputs[0])
                return 'apply_event_memory',dict(action='create',value=value,corrects_failures=[token.group() if token else 'missing-token'])
            if step==4:return 'complete_memory_stage',dict(outcome='committed')
            return None,None
        self.provider.tool_probe=probe
        self.message();job=self.request();self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.assertRegex(observed[0],r'failure_id=mwf_[a-f0-9]{64}')
        self.assertIn('unresolved_write_failure',observed[2]);self.assertIn('failure_ids=',observed[2])
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM extraction_commits WHERE job_id=? AND phase='event'",(job,)).fetchone()[0],2)
            self.assertEqual(c.execute('SELECT count(*) FROM memory_write_attempts WHERE job_id=? AND resolved=0',(job,)).fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)
        calls=[m for request in self.provider.calls for m in request['input'] if m.get('type')=='function_call' and m.get('name')=='apply_event_memory']
        self.assertTrue(any('corrects_failures' in json.loads(c['arguments']) for c in calls))
