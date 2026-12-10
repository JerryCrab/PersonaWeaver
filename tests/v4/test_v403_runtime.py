"""Actual production dsh/HTTP with LOCAL SYNTHETIC Responses, never a real model."""
import json
import unittest
from unittest.mock import patch
from DeepSeekRP.tests.v4 import test_p3_runtime as fixtures


def task(body):
    found=None
    for message in body['input']:
        for block in message.get('content',[]) if isinstance(message.get('content'),list) else []:
            try:
                value=json.loads(block.get('text',''))
                if value.get('kind') in ('summary_task','persona_evolution_task','extraction_task'):found=value
            except (ValueError,AttributeError):pass
    return found


class EvolutionWireTests(unittest.TestCase):
    setUp=fixtures.P3RuntimeTests.setUp
    message=fixtures.P3RuntimeTests.message

    def install(self,mode='apply'):
        self.evolution_requests=[]
        def probe(body,unused,position,name,args):
            current=task(body)
            if not current:return name,args
            if current['kind']=='extraction_task':
                calls=[m for m in body['input'][position:] if m.get('type')=='function_call']
                return (None,None) if any(m['name']=='complete_memory_stage' for m in calls) else ('complete_memory_stage',dict(outcome='no_change'))
            if current['kind']=='summary_task':
                if getattr(self,'add_tail',False):
                    self.add_tail=False;self.message('boundary-tail-not-evolution')
                self.provider.response_text='合成压缩摘要，不包含完整上下文锚点';return None,None
            if current['kind']=='persona_evolution_task':
                self.evolution_requests.append(body)
                if mode=='text':return None,None
                if mode=='schema':return 'apply_persona_evolution',dict(expected_revision='invalid',operations=[])
                if mode in ('native-add','native-modify'):
                    bad=dict(action=mode.split('-')[1],category='性格',text='对[人物:synthetic-member]的喜好非常熟悉')
                    if bad['action']=='modify':bad['id']=next(s['entries'][0]['id'] for s in current['data']['persona']['sections'] if s['name']=='性格')
                    return 'apply_persona_evolution',dict(expected_revision=current['data']['persona']['revision'],operations=[dict(action='add',category='兴趣话题',text='合成长期兴趣'),bad])
                if mode=='conflict':
                    old=self.app.personas.get('b');self.app.personas.save('b',old['value'],old['revision'])
                return 'apply_persona_evolution',dict(expected_revision=current['data']['persona']['revision'],operations=[dict(action='add',category='性格',text='对长期经验保持反思')])
            return name,args
        self.provider.tool_probe=probe

    def test_actual_wire_full_context_once_before_freeze_and_rotation_retry(self):
        self.install();self.add_tail=True;self.message('仅有效上下文存在的锚点 alpha-synthetic')
        old=self.app.personas.freeze(self.session,'b')
        saved=self.app.personas.get('b');self.app.personas.save('b',{**saved['value'],'扩展字段':['完整扩展锚点']},saved['revision'])
        job=self.app.rotations.trigger(self.session);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.assertEqual(len(self.evolution_requests),1)
        body=self.evolution_requests[0];input=task(body)['data']['persona']
        self.assertEqual(input['revision'],2)
        self.assertTrue(all(e['id'].startswith('pe_') for s in input['sections'] for e in s['entries']))
        self.assertIn('安全守则',[s['name'] for s in input['sections']]);self.assertIn('扩展字段',[s['name'] for s in input['sections']])
        self.assertIn('alpha-synthetic',json.dumps(body,ensure_ascii=False))
        self.assertNotIn('boundary-tail-not-evolution',json.dumps(body,ensure_ascii=False))
        summary=next(b for b in self.provider.calls if task(b) and task(b)['kind']=='summary_task')
        self.assertEqual(body['input'][:len(summary['input'])],summary['input'])
        self.assertEqual(self.app.personas.get('b')['revision'],3)
        self.assertEqual(self.app.personas.freeze(self.session,'b'),old)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT status FROM persona_evolutions').fetchone()[0],'applied')
            self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)
            candidate=c.execute('SELECT new_session FROM rotations').fetchone()[0]
            self.assertIsNone(c.execute('SELECT 1 FROM epoch_personas WHERE session_id=?',(candidate,)).fetchone())
        original=self.app.dsh.request
        def fail(method,**kwargs):
            if method=='install_seed':raise RuntimeError('synthetic install failure')
            return original(method,**kwargs)
        with patch.object(self.app.dsh,'request',side_effect=fail):
            with self.assertRaises(RuntimeError):self.app.rotations.run(job)
        self.assertEqual(self.app.personas.get('b')['revision'],3)
        with self.app.db.transaction() as c:c.execute("UPDATE rotations SET status='ready' WHERE job_id=?",(job,))
        self.app.rotations.run(job)
        self.assertEqual(self.app.personas.freeze(candidate,'b')['revision'],3)
        self.app.jobs.run(job);self.assertEqual(len(self.evolution_requests),1)

    def test_conflict_and_no_submission_each_one_request(self):
        self.install('conflict');self.message();job=self.app.rotations.trigger(self.session);self.app.jobs.run(job)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT status FROM persona_evolutions').fetchone()[0],'conflict')
        self.assertEqual(len(self.evolution_requests),1)
        self.app.rotations.run(job)
        self.session=self.app.control.scope(self.row['scope'])['session_id']
        self.install('text');self.message('第二轮合成输入');job=self.app.rotations.trigger(self.session);self.app.jobs.run(job)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT status FROM persona_evolutions WHERE job_id=?',(job,)).fetchone()[0],'no_submission')
        self.assertEqual(len(self.evolution_requests),1)

    def test_budget_rejects_whole_evolution_without_request(self):
        self.install();self.message();job=self.app.rotations.trigger(self.session)
        original=self.app.dsh.request
        def oversized(method,**kwargs):
            if method=='evolve':
                # Synthetic host payload exercises actual native admission; no truncation.
                kwargs['data']['instruction']='预算合成内容'*300000
            return original(method,**kwargs)
        with patch.object(self.app.dsh,'request',side_effect=oversized):self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT status FROM persona_evolutions').fetchone()[0],'skipped_budget')
            self.assertEqual(c.execute('SELECT status FROM rotations').fetchone()[0],'ready')
        self.assertEqual(len(self.evolution_requests),0)

    def test_failed_summary_has_no_evolution(self):
        self.install();self.message();self.provider.response_status='incomplete'
        job=self.app.rotations.trigger(self.session);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM persona_evolutions').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM conversation_summaries').fetchone()[0],0)
        self.assertEqual(self.evolution_requests,[])

    def test_schema_rejection_closes_without_continuation_and_retains_proposal(self):
        self.install('schema');self.message();job=self.app.rotations.trigger(self.session);self.app.jobs.run(job)
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM persona_evolutions').fetchone()
            self.assertEqual(row['status'],'rejected');self.assertIn('invalid',row['proposal_json'])
        self.assertEqual(len(self.evolution_requests),1);self.assertEqual(self.app.personas.get('b')['revision'],1)

    def test_domain_storage_failure_is_terminal_failed_without_reproposal(self):
        self.install();self.message();job=self.app.rotations.trigger(self.session)
        with patch('DeepSeekRP.personaweaver.evolution.commit',side_effect=RuntimeError('synthetic storage failure')):self.app.jobs.run(job)
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM persona_evolutions').fetchone();self.assertEqual(row['status'],'failed');self.assertIn('operations',row['proposal_json'])
        self.assertEqual(len(self.evolution_requests),1);self.assertEqual(self.app.personas.get('b')['revision'],1)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')

    def _assert_native_marker_wire_rejected(self,action):
        self.install('native-'+action);self.message()
        before=self.app.personas.get('b');job=self.app.rotations.trigger(self.session)
        self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        self.assertEqual(len(self.evolution_requests),1)
        submitted=task(self.evolution_requests[0])['data']['persona']
        self.assertEqual(submitted['revision'],before['revision'])
        with self.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM persona_evolutions WHERE job_id=?',(job,)).fetchone()
            self.assertEqual(row['status'],'rejected')
            self.assertEqual(json.loads(row['result_json']),dict(status='rejected',reason='evolution_member_marker'))
            ops=json.loads(row['proposal_json'])['operations']
            self.assertEqual(ops[1]['action'],action);self.assertEqual(ops[1]['text'],'对[人物:synthetic-member]的喜好非常熟悉')
            self.assertEqual(c.execute("SELECT count(*) FROM persona_versions WHERE bot_id='b'").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT count(*) FROM persona_structures WHERE bot_id='b'").fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT status FROM rotations WHERE job_id=?',(job,)).fetchone()[0],'ready')
        self.assertEqual(self.app.personas.get('b'),before)
        calls=len(self.provider.calls)
        late=self.app.tool(row['session_id'],'apply_persona_evolution',dict(expected_revision=before['revision'],operations=[]),'late-retry')
        self.assertEqual(late,dict(status='stage_closed'))
        self.app.jobs.run(job)
        self.assertEqual(len(self.provider.calls),calls)
        self.assertEqual(self.app.personas.get('b'),before)

    def test_native_marker_add_rejected_without_model_continuation(self):
        self._assert_native_marker_wire_rejected('add')

    def test_native_marker_modify_rejected_without_model_continuation(self):
        self._assert_native_marker_wire_rejected('modify')
