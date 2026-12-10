"""P4 实际本地 Responses/dsh：人格冻结、总结、轮换与恢复。"""
import json
import unittest
from DeepSeekRP.tests.v4 import test_p3_runtime as p3
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.tests.v4.test_runtime import NODE

def typed_message(m,kinds):
    if m.get('role')!='user':return False
    for b in m.get('content',[]):
        try:
            if json.loads(b.get('text','{}')).get('kind') in kinds:return True
        except (ValueError,AttributeError):pass
    return False

def summary_message(m):return typed_message(m,{'conversation_summary'})

class RotationTests(p3.P3RuntimeTests):
    def setUp(self):
        super().setUp()
        # 原P4容量故障用例继续使用32K明确fixture；新产品256K默认另由T17验证。
        cfg=self.app.config.snapshot();v=cfg['value']
        v['model'].update(context_window=32000,max_tokens=1600)
        v['rotation'].update(target_tokens=32000,soft_percent=60,hard_percent=85,reserve_tokens=2000)
        v['execution'].update(extract_output_tokens=1600,summary_output_tokens=1600)
        self.app.config.update(v,cfg['revision'])

    # Reuse setup helpers, not inherited P3 cases (those remain in their own module).
    def summary_provider(self):
        def probe(body,task,position,name,args):
            last=next((m for m in reversed(body['input']) if m.get('role')=='user'),{})
            text=json.dumps(last,ensure_ascii=False)
            if 'summary_task' in text:
                self.provider.response_text=getattr(self.provider,'summary_text','合成会话总结：活动讨论尚未结束，明天继续。人物 p 的称呼需要结合原发言；机器人内部推测不是事实。')
                self.provider.response_status=getattr(self.provider,'summary_status','completed')
                return None,None
            return name,args
        self.provider.tool_probe=probe

    def test_rotation_summary_persona_tail_and_cold(self):
        self.summary_provider();self.message('合成未完话题：明天继续讨论活动')
        old=self.session;job=self.app.rotations.trigger(old)
        frozen=self.app.personas.freeze(old,'b')
        self.app.prompts.save('context_extract_notice','后续编辑不得漂移到既有父epoch',1)
        saved=self.app.personas.get('b');self.app.personas.save('b',{**saved['value'],'姓名':'第二版名字'},saved['revision'])
        import threading
        self.provider.block_phase='event'
        worker=threading.Thread(target=self.app.jobs.run,args=(job,));worker.start()
        try:
            self.assertTrue(self.provider.child_started.wait(10))
            self.message('S之后的合成聊天尾部')
            self.assertTrue(worker.is_alive())
        finally:self.provider.release.set();worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.app.rotations.run(job)
        row=self.app.control.scope(self.row['scope']);self.assertNotEqual(row['session_id'],old)
        self.assertEqual(row['generation'],self.row['generation']+1)
        self.session=row['session_id']
        self.message('轮换后的新输入')
        wire=self.provider.calls[-1]
        self.assertIn('第二版名字',json.dumps(wire['input'][0],ensure_ascii=False))
        bodies=[json.dumps(m,ensure_ascii=False) for m in wire['input']]
        summary=next(i for i,m in enumerate(wire['input']) if summary_message(m))
        tail=next(i for i,m in enumerate(bodies) if 'S之后的合成聊天尾部' in m)
        self.assertLess(summary,tail)
        self.assertEqual(sum(summary_message(m) for m in wire['input']),1)
        for request in self.provider.calls:self.assertEqual(request['tools'],wire['tools'])
        for request in self.provider.calls:
            if any(typed_message(m,{'extraction_task','summary_task'}) for m in request['input']):self.assertNotIn('第二版名字',json.dumps(request['input'][0],ensure_ascii=False))
        seen=set()
        for request in self.provider.calls:
            notices=[]
            for index,message in enumerate(request['input']):
                if message.get('role')!='user':continue
                for block in message.get('content',[]):
                    try:value=json.loads(block.get('text',''))
                    except (ValueError,AttributeError):continue
                    if value.get('kind') in ('extraction_task','summary_task'):notices.append((index,value))
            if not notices:continue
            self.assertEqual([m for m in request['input'] if m.get('role') in ('system','developer')],[{'role':'system','content':frozen['rendered']}])
            keys=[]
            for index,notice in notices:
                key=(notice['kind'],notice['data'].get('phase') if notice['kind']=='extraction_task' else None)
                keys.append(key);seen.add(key)
                self.assertEqual(notice['data']['role_notice'],frozen['extraction_notice'])
                self.assertEqual(notice['data']['role'],'extract')
                self.assertGreaterEqual(index,len(self.provider.calls[0]['input']))
                self.assertNotIn('后续编辑不得漂移',json.dumps(notice,ensure_ascii=False))
            self.assertEqual(len(keys),len(set(keys))) # 每阶段一次通知，后续工具步沿用而不重复append
            if ('summary_task',None) in keys:
                self.assertEqual(keys[-1],('summary_task',None))
                self.assertEqual([phase for kind,phase in keys if kind=='extraction_task'],['event','profile','knowledge'])
        self.assertEqual(seen,{('extraction_task','event'),('extraction_task','profile'),('extraction_task','knowledge'),('summary_task',None)})
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.message('冷恢复后的输入')
        self.assertIn('第二版名字',json.dumps(self.provider.calls[-1]['input'][0],ensure_ascii=False))
        self.assertEqual(sum(summary_message(m) for m in self.provider.calls[-1]['input']),1)

    def test_empty_tail_and_summary_failures_resume_without_rewriting_memory(self):
        self.summary_provider();self.message();job=self.app.rotations.trigger(self.session)
        self.provider.summary_text='';self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM conversation_summaries').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],2)
        self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],self.session)
        self.provider.summary_text='过长'*7000;self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        self.provider.summary_text='截断总结';self.provider.summary_status='incomplete';self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        self.provider.summary_status='completed';self.provider.summary_text='合成完整总结：尚未完成的话题继续讨论。'
        self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        self.app.rotations.run(job)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM conversation_summaries').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],2)
        self.session=self.app.control.scope(self.row['scope'])['session_id'];self.message('新输入')
        self.assertEqual(sum(summary_message(m) for m in self.provider.calls[-1]['input']),1)

    def test_candidate_checkpoint_crash_before_cas_and_late_generation(self):
        from unittest.mock import patch
        class Crash(BaseException):pass
        self.summary_provider();self.message();old=self.session;job=self.app.rotations.trigger(old);self.app.jobs.run(job)
        original=self.app.dsh.request
        def request(method,**kwargs):
            result=original(method,**kwargs)
            if method=='verify_seed':raise Crash()
            return result
        with patch.object(self.app.dsh,'request',side_effect=request):
            with self.assertRaises(Crash):self.app.rotations.run(job)
        self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],old)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        calls=len(self.provider.calls);self.app.rotations.run(job)
        self.assertEqual(len(self.provider.calls),calls)
        current=self.app.control.scope(self.row['scope']);self.assertNotEqual(current['session_id'],old)
        with self.assertRaises(PermissionError):self.app.tool(old,'send_group_message',{'text':'late'},'late')
        self.app.rotations.run(job);self.assertEqual(self.app.control.scope(self.row['scope'])['generation'],current['generation'])

    def test_summary_persistence_failure_reuses_durable_result_and_guards(self):
        from unittest.mock import patch
        self.summary_provider();base=self.provider.tool_probe
        writes=['apply_event_memory','apply_profile_memory','apply_knowledge_memory','send_group_message']
        evolution_requests=[]
        def probe(body,task,pos,name,args):
            # A recovered summary result is reused; only the newly enabled evolution may request a model.
            last=next((m for m in reversed(body['input']) if m.get('role')=='user'),{})
            if typed_message(last,{'persona_evolution_task'}):
                value=next(json.loads(b['text']) for b in last['content'] if b.get('type')=='input_text')
                evolution_requests.append(body)
                return 'apply_persona_evolution',dict(expected_revision=value['data']['persona']['revision'],operations=[])
            name,args=base(body,task,pos,name,args)
            marker=next((i for i,m in reversed(list(enumerate(body['input']))) if typed_message(m,{'summary_task'})),None)
            if marker is not None:
                used=[m.get('name') for m in body['input'][marker:] if m.get('type')=='function_call']
                pending=next((x for x in writes if x not in used),None)
                if pending:return pending,{'text':'forbidden'} if pending=='send_group_message' else {'id':'p' if pending=='apply_profile_memory' else 'scope','expected_revision':0,'value':{'action':'delete'}}
            return name,args
        self.provider.tool_probe=probe;self.message();job=self.app.rotations.trigger(self.session)
        def fail_save(job_id,state,text):
            from DeepSeekRP.personaweaver.write_errors import WriteDenied
            for method in writes:
                with self.assertRaises(WriteDenied) as denied:self.app.jobs.tool(state['child_session'],method,{'text':'forbidden'} if method=='send_group_message' else {},'denied:'+method)
                self.assertIn('actual_phase=summary',str(denied.exception))
            raise OSError('synthetic_save_failure')
        with patch.object(self.app.jobs,'save_summary',side_effect=fail_save):self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM conversation_summaries').fetchone()[0],0)
        wire=json.dumps(self.provider.calls[-1],ensure_ascii=False)
        for kind in ('event','profile','knowledge'):
            self.assertIn('required_phase='+kind,wire)
        self.assertIn('actual_phase=summary',wire);self.assertIn('summary_cannot_send',wire)
        count=len(self.provider.calls);self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        self.assertEqual(len(self.provider.calls),count+1)
        self.assertEqual(evolution_requests,self.provider.calls[count:])
        # Exactly one evolution request, no repeated summary request and no continuation after its tool.
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT status FROM persona_evolutions WHERE job_id=?',(job,)).fetchone()[0],'no_change')
            self.assertEqual(c.execute('SELECT count(*) FROM conversation_summaries').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)

    def test_images_tool_pairs_latest_memory_and_second_summary(self):
        import base64
        self.summary_provider();base=self.provider.tool_probe
        self.app.memory.apply(('b','group','g'),'knowledge','scope',0,{'entries':[{'entry_id':'knowledge-tail','category':'term_definition','text':'长期知识','basis':'definition','keywords':['长期知识']}]},'seed-knowledge')
        self.message('长期知识');job=self.app.rotations.trigger(self.session)
        def probe(body,task,pos,name,args):
            if task:return base(body,task,pos,name,args)
            if not any(m.get('name')=='read_memory' for m in body['input']):return 'read_memory',{'kind':'knowledge','id':'scope'}
            return name,args
        self.provider.tool_probe=probe
        from pathlib import Path
        png=Path('agent_runtime/tests/synthetic.png').read_bytes()
        self.i+=1
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=f'm{self.i}',text='T中的原图',segments=[{'type':'text','text':'图前'},{'type':'image','inline':base64.b64encode(png).decode(),'mime':'image/png'},{'type':'text','text':'图后'}]),'test')
        self.app._drain(self.row['scope']);self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
        self.app.jobs.run(job);self.app.rotations.run(job);self.session=self.app.control.scope(self.row['scope'])['session_id'];self.message('接续原图')
        wire=self.provider.calls[-1];images=[b for m in wire['input'] for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='input_image']
        self.assertEqual(len(images),1);self.assertIn(base64.b64encode(png).decode(),json.dumps(images))
        calls=[m['call_id'] for m in wire['input'] if m.get('type')=='function_call'];results=[m['call_id'] for m in wire['input'] if m.get('type')=='function_call_output'];self.assertEqual(calls,results)
        self.assertIn('小明',json.dumps(wire,ensure_ascii=False));self.assertIn('长期知识',json.dumps(wire,ensure_ascii=False))
        self.provider.tool_probe=base;self.provider.summary_text='第二次总结：已纠正活动时间；他指小明。未完事项保留；早期原图已离开窗口，不能推测精确细节。'
        second=self.app.rotations.trigger(self.session);self.app.jobs.run(second);self.assertEqual(self.app.jobs.get(second)['status'],'complete');self.app.rotations.run(second)
        self.session=self.app.control.scope(self.row['scope'])['session_id'];self.message('第二次轮换后')
        self.assertEqual(sum(summary_message(m) for m in self.provider.calls[-1]['input']),1)
        self.assertIn('第二次总结',json.dumps(self.provider.calls[-1],ensure_ascii=False))
        self.assertFalse(any(b.get('type')=='input_image' for m in self.provider.calls[-1]['input'] for b in m.get('content',[]) if isinstance(b,dict)))

    def test_step_hard_budget_persistent_queue_and_safe_continuation(self):
        from unittest.mock import patch
        self.summary_provider();base=self.provider.tool_probe
        self.provider.response_text='A'*60000;self.message('合成大历史')
        self.provider.response_text='内部回应';old=self.session
        job=self.app.rotations.trigger(old)
        def probe(body,task,pos,name,args):
            if task:return base(body,task,pos,name,args)
            if not any(m.get('name')=='read_memory' for m in body['input']):return 'read_memory',{'kind':'knowledge','id':'scope'}
            return None,None
        self.provider.tool_probe=probe
        original=self.app.tool
        def tool(session,method,args,operation):
            value=original(session,method,args,operation)
            if session==old and method=='read_memory':return dict(value,synthetic_padding='B'*40000)
            return value
        # DomainServer captured bound tool; fault injection retains real HTTP/tool execution.
        server=self.app.domain;prior=server.call;server.call=tool
        try:
            self.i+=1;seq=self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=f'm{self.i}',text='工具后继预算',segments=[]),'test')['seq']
            calls=len(self.provider.calls);self.app._drain(self.row['scope'])
        finally:server.call=prior
        self.assertEqual(len(self.provider.calls),calls+1)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT status FROM inputs WHERE seq=?',(seq,)).fetchone()[0],'queued')
            self.assertEqual(c.execute('SELECT count(*) FROM input_continuations').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT status,error_code FROM runtime_diagnostics WHERE input_seq=? ORDER BY id DESC LIMIT 1',(seq,)).fetchone()[:],('paused','hard_watermark'))
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app.jobs.run(job);self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.app.rotations.run(job);self.session=self.app.control.scope(self.row['scope'])['session_id']
        self.app._drain(self.row['scope'])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
        wire=self.provider.calls[-1]
        self.assertEqual(sum(m.get('name')=='read_memory' for m in wire['input']),1)
        self.assertEqual(sum(typed_message(m,{'continuation'}) for m in wire['input']),1)
        self.assertNotIn('A'*1000,json.dumps(wire))

    def test_memory_cas_race_rebuilds_and_post_switch_crash_is_idempotent(self):
        from unittest.mock import patch
        from contextlib import contextmanager
        from DeepSeekRP.personaweaver.storage import Conflict
        self.summary_provider();self.message();old=self.session;job=self.app.rotations.trigger(old)
        self.assertEqual(self.app.rotations.trigger(old),job)
        self.app.jobs.run(job);original=self.app.dsh.request
        with patch.object(self.app,'_ensure_dsh',side_effect=RuntimeError('synthetic_initialization_failure')):
            with self.assertRaises(RuntimeError):self.app.rotations.run(job)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT status FROM rotations WHERE job_id=?',(job,)).fetchone()[0],'failed')
        self.app.rotations.retry(job)
        def changed(method,**kwargs):
            result=original(method,**kwargs)
            if method=='verify_seed':
                value=self.app.memory.read(('b','group','g'),'profile','p')
                entry=value['entries'][0]
                self.app.memory.apply(('b','group','g'),'profile','p',value['revision'],{'entries':[dict(entry_id=entry['entry_id'],category=entry['category'],basis=entry['basis'],text='最新称呼')]},'concurrent-model-commit')
            return result
        with patch.object(self.app.dsh,'request',side_effect=changed):
            with self.assertRaises(Conflict):self.app.rotations.run(job)
        self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],old)
        self.app.rotations.retry(job)
        class Crash(BaseException):pass
        transaction=self.app.db.transaction
        @contextmanager
        def after_commit(*args,**kwargs):
            with transaction(*args,**kwargs) as c:yield c
            if not kwargs.get('read_only'):
                with transaction(read_only=True) as c:complete=c.execute("SELECT 1 FROM rotations WHERE job_id=? AND status='complete'",(job,)).fetchone()
                if complete:raise Crash()
        with patch.object(self.app.db,'transaction',side_effect=after_commit):
            with self.assertRaises(Crash):self.app.rotations.run(job)
        expected=self.app.control.scope(self.row['scope']);self.assertNotEqual(expected['session_id'],old)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app.rotations.run(job);self.assertEqual(self.app.control.scope(self.row['scope']),expected)
        self.session=expected['session_id'];self.message('新epoch确认最新称呼')
        self.assertIn('最新称呼',json.dumps(self.provider.calls[-1],ensure_ascii=False))

    def test_single_oversized_input_fails_without_starving_following_message(self):
        self.message();calls=len(self.provider.calls)
        self.i+=1;large=self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=f'm{self.i}',text='X'*40000,segments=[]),'test')['seq']
        self.app._drain(self.row['scope']);self.assertEqual(len(self.provider.calls),calls)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT status FROM inputs WHERE seq=?',(large,)).fetchone()[0],'failed')
        self.message('正常后续不饥饿');self.assertEqual(len(self.provider.calls),calls+1)

# Prevent unittest from repeating inherited cases through this fixture subclass.
for _name in dir(p3.P3RuntimeTests):
    if _name.startswith('test_'):setattr(RotationTests,_name,None)
