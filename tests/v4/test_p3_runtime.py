"""P3 production driver with local Responses server; inspect actual HTTP inputs."""
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.tests.v4.test_runtime import NODE


def is_extraction(request):
    for message in request['input']:
        if message.get('role')!='user':continue
        for block in message.get('content',[]):
            try:
                if json.loads(block.get('text','{}')).get('kind')=='extraction_task':return True
            except (ValueError,AttributeError):pass
    return False

class JobProvider(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.server.calls.append(body)
        inputs=body['input'];task=None;position=0
        for i,m in enumerate(inputs):
            if m.get('role')!='user':continue
            for block in m.get('content',[]):
                if not isinstance(block,dict):continue
                try:v=json.loads(block.get('text',''))
                except (ValueError,TypeError):continue
                if v.get('kind')=='extraction_task':task=v['data'];position=i
        name=args=None
        if task:
            phase=task['phase'];self.server.child_started.set()
            if self.server.block_phase==phase:self.server.release.wait(15)
            if self.server.fail_phase==phase:
                self.send_response(500);self.end_headers();return
            calls=[m for m in inputs[position:] if m.get('type')=='function_call']
            names=[m['name'] for m in calls]
            if self.server.propose_forbidden and 'send_group_message' not in names:name,args='send_group_message',{'text':'child forbidden'}
            elif phase=='event':
                if 'complete_memory_stage' not in names:name,args='complete_memory_stage',dict(outcome='no_change')
            else:
                kind='profile' if phase=='profile' else 'knowledge';target='p' if kind=='profile' else 'scope'
                if 'read_memory' not in names:name,args='read_memory',dict(kind=kind,id=target)
                elif f'apply_{kind}_memory' not in names:
                    read_call=next(m for m in reversed(calls) if m['name']=='read_memory')
                    result=next((json.loads(m['output']) for m in inputs[position:] if m.get('type')=='function_call_output' and m.get('call_id')==read_call['call_id']),{})
                    if result.get('revision',0)>0:
                        if 'complete_memory_stage' not in names:name,args='complete_memory_stage',dict(outcome='no_change')
                    else:
                        name=f'apply_{kind}_memory'
                    entry=dict(entry_id='entry-'+kind,category='preferred_address' if kind=='profile' else 'term_definition',text='小明' if kind=='profile' else '长期知识',basis='self_report' if kind=='profile' else 'definition')
                    if name==f'apply_{kind}_memory':args=dict(id=target,expected_revision=0,value={'entries':[entry]}) if kind=='profile' else dict(action='create',value={k:v for k,v in entry.items() if k!='entry_id'})
                elif 'complete_memory_stage' not in names:name,args='complete_memory_stage',dict(outcome='committed')
        elif self.server.request_job:
            names=[m.get('name') for m in inputs if m.get('type')=='function_call']
            if 'request_memory_update' not in names:name,args='request_memory_update',dict(kind='person',target_person_id='p',instruction='保留本人称呼')
        if getattr(self.server,'tool_probe',None):name,args=self.server.tool_probe(body,task,position,name,args)
        n=len(self.server.calls)
        item=({'type':'function_call','id':f'fc{n}','call_id':f'call{n}','name':name,'arguments':json.dumps(args)} if name else
              {'type':'message','id':f'msg{n}','role':'assistant','content':[{'type':'output_text','text':getattr(self.server,'response_text','内部虚构：p喜欢火星旅行，不是人类声明'),'annotations':[]}]})
        events=[{'type':'response.created','response':{'id':'r'}},{'type':'response.output_item.added','output_index':0,'item':item},{'type':'response.output_item.done','output_index':0,'item':item},{'type':'response.completed','response':{'id':'r','status':getattr(self.server,'response_status','completed'),'incomplete_details':{'reason':'max_output_tokens'} if getattr(self.server,'response_status','completed')=='incomplete' else None,'output':[item],'usage':{'input_tokens':10,'output_tokens':2,'total_tokens':12}}}]
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
        try:self.wfile.write(''.join('data: '+json.dumps(e)+'\n\n' for e in events).encode())
        except BrokenPipeError:pass


def synthetic_old_contract(root, session, keep_completion=False):
    """仅隔离测试：降为旧四/五工具持久头，保留全部消息/阶段。"""
    from pathlib import Path
    changed=0
    for path in (Path(root)/'dsh'/'sessions').rglob('*.jsonl'):
        lines=[json.loads(line) for line in path.read_text().splitlines()]
        if not lines or lines[0].get('id')!=session:continue
        for event in lines:
            if event.get('type')=='request/header':
                header=event['data']['header'];header['tools']=[t for t in header['tools'] if t['name'] not in (('apply_profile_memory','apply_knowledge_memory') if keep_completion else ('complete_memory_stage','apply_profile_memory','apply_knowledge_memory'))]
                for tool in header['tools']:
                    if tool['name']=='apply_event_memory':tool['name']='apply_memory'
                changed+=1
        path.write_text(''.join(json.dumps(line,ensure_ascii=False)+'\n' for line in lines))
    assert changed,'synthetic persisted request header missing'


class P3RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,{'PW_TEST_KEY':'synthetic'});env.start();self.addCleanup(env.stop)
        self.provider=ThreadingHTTPServer(('127.0.0.1',0),JobProvider)
        for k,v in dict(calls=[],child_started=threading.Event(),release=threading.Event(),block_phase=None,fail_phase=None,request_job=False,propose_forbidden=False).items():setattr(self.provider,k,v)
        threading.Thread(target=self.provider.serve_forever,daemon=True).start();self.addCleanup(self.provider.server_close);self.addCleanup(self.provider.shutdown)
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        cfg=self.app.config.snapshot();cfg['value']['model'].update(base_url=f'http://127.0.0.1:{self.provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');self.app.config.update(cfg['value'],cfg['revision'])
        self.row=self.app.control.configure_scope('b','group','g','test',True);self.session=self.row['session_id'];self.i=0

    def message(self,text='本人叫小明'):
        self.i+=1
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=f'm{self.i}',text=text,segments=[]),'test')
        self.app._drain(self.row['scope'])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')

    def request(self):
        self.app.jobs.request(self.session,dict(kind='all',instruction='三阶段提取'),'manual',manual=True)
        return 'manual'

    def test_three_stage_actual_fork_concurrency_prefix_and_notifications(self):
        self.message();job=self.request();self.provider.block_phase='event';self.provider.propose_forbidden=True
        worker=threading.Thread(target=self.app.jobs.run,args=(job,));worker.start()
        try:
            self.assertTrue(self.provider.child_started.wait(10))
            self.message('fork之后的新群消息')
            self.assertTrue(worker.is_alive())
        finally:self.provider.release.set();worker.join(30)
        self.assertFalse(worker.is_alive());state=self.app.jobs.get(job);self.assertEqual(state['status'],'complete',state)
        self.assertEqual(state['notification'],'delivered',state)
        self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],self.session)
        self.assertEqual(self.app.control.status()['deliveries'],[])
        self.app._refresh(self.session)
        self.message('小明 长期知识')
        history=self.app.dsh.request('history',session=self.session)['messages'];self.assertIn('job_result',json.dumps(history))
        self.assertIn('长期知识',json.dumps(history,ensure_ascii=False))
        first=self.provider.calls[0]
        children=[r for r in self.provider.calls if is_extraction(r)]
        self.assertTrue(children)
        for r in self.provider.calls:
            self.assertEqual(first['tools'],r['tools'])
            self.assertEqual([m for m in r['input'] if m.get('role') in ('system','developer')],[{'role':'system','content':self.app.personas.freeze(self.session,self.row['bot_id'])['rendered']}])
        for r in children:
            self.assertNotIn('fork之后',json.dumps(r,ensure_ascii=False))
            self.assertEqual(r['input'][:len(first['input'])],first['input'])
            self.assertIn(self.app.personas.freeze(self.session,self.row['bot_id'])['extraction_notice'],json.dumps(r,ensure_ascii=False)) # 冻结角色在真实控制消息中；父首部/前缀逐字保留
        self.assertIn('send denied',json.dumps(children))
        from DeepSeekRP.personaweaver.memory_contract import prompt_contract
        seen=set()
        for request in children:
            for message in request['input']:
                if message.get('role')!='user':continue
                for block in message.get('content',[]):
                    try:task=json.loads(block.get('text',''))
                    except (ValueError,AttributeError):continue
                    if task.get('kind')=='extraction_task':
                        data=task['data'];seen.add(data['phase'])
                        self.assertEqual(data['write_memory_contract'],prompt_contract(data['phase']))
        self.assertEqual(seen,{'event','profile','knowledge'})
        profile=self.app.memory.read(('b','group','g'),'profile','p');self.assertEqual(profile['entries'][0]['text'],'小明');self.assertNotIn('火星',json.dumps(profile,ensure_ascii=False))

    def test_immediate_job_id_full_request_turn_and_cold_retry_partial_commits(self):
        self.provider.request_job=True;self.message()
        jobs=self.app.jobs.view(self.row['scope'])['jobs'];self.assertEqual(len(jobs),1)
        job=jobs[0]['operation_id'];self.assertEqual(jobs[0]['status'],'queued')
        self.app.dsh.close();self.app.opened.clear()
        self.app.jobs.run(job);state=self.app.jobs.get(job);self.assertEqual(state['status'],'complete',state)
        child=[r for r in self.provider.calls if is_extraction(r)][0]
        outputs=[json.loads(m['output']) for m in child['input'] if m.get('type')=='function_call_output']
        self.assertTrue(any(o.get('job_id')==job and o.get('status')=='queued' for o in outputs))
        self.assertIn('本人叫小明',json.dumps(child,ensure_ascii=False))
        # Separate all-stage job: event and profile no_change/commit survive failure in knowledge.
        self.message('second scope turn');self.request();self.provider.fail_phase='knowledge'
        self.app.jobs.run('manual');state=self.app.jobs.get('manual');self.assertEqual(state['status'],'failed',state)
        self.assertEqual(state['phase'],'knowledge')
        self.assertEqual([x['status'] for x in self.app.jobs.view(self.row['scope'])['jobs'][0]['stages']],['complete','complete','failed'])
        cursor=state['snapshot_cursor'];self.app.dsh.close();self.app.opened.clear()
        self.provider.fail_phase=None
        self.app.jobs.retry('manual');self.app.jobs.run('manual')
        state=self.app.jobs.get('manual');self.assertEqual(state['snapshot_cursor'],cursor);self.assertEqual(state['status'],'complete',state)
        # Synthetic model proposing revision 0 on an already edited profile must not overwrite it.
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)

    def test_interrupted_child_cold_restart_and_no_duplicate_commits(self):
        self.message();job=self.request();self.provider.block_phase='knowledge'
        worker=threading.Thread(target=self.app.jobs.run,args=(job,));worker.start()
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            state=self.app.jobs.get(job)
            if state['phase']=='knowledge' and any('knowledge' in json.dumps(r) and is_extraction(r) for r in self.provider.calls):break
            time.sleep(.05)
        self.assertEqual(state['phase'],'knowledge')
        frozen=self.provider.calls[-1]
        self.app.dsh.process.kill();self.app.dsh.process.wait(timeout=5)
        self.provider.release.set();worker.join(10);self.assertFalse(worker.is_alive())
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)
        # Recreate the actual Python owner and cold dsh; simulate lost final coordinator status.
        with self.app.db.transaction() as c:c.execute("UPDATE jobs SET status='running' WHERE operation_id=?",(job,))
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        state=self.app.jobs.get(job);self.assertEqual(state['status'],'interrupted');cursor=state['snapshot_cursor']
        self.provider.block_phase=None;self.app.jobs.retry(job);self.app.jobs.run(job)
        state=self.app.jobs.get(job);self.assertEqual(state['status'],'complete',state);self.assertEqual(state['snapshot_cursor'],cursor)
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)
        self.assertEqual(self.app.memory.read(('b','group','g'),'knowledge','scope')['revision'],1)
        self.assertEqual(len(self.app.jobs.view(self.row['scope'])['jobs'][0]['commits']),2)
        resumed=[r for r in self.provider.calls if is_extraction(r)][-1]
        self.assertEqual(resumed['input'][:len(frozen['input'])],frozen['input'])
        self.assertEqual(resumed['tools'],frozen['tools']);self.assertEqual(resumed['model'],frozen['model'])
        before=len(self.provider.calls);self.app.jobs.notify(self.session);self.app.jobs.notify(self.session)
        self.assertEqual(before,len(self.provider.calls))
        history=self.app.dsh.request('history',session=self.session)['messages']
        notices=[m for m in history if 'job_result' in json.dumps(m) and '"complete"' in json.dumps(m).replace('\\"','"')]
        self.assertEqual(len(notices),1)

    def test_actual_scheduler_serializes_scope_writers(self):
        self.message();first=self.request()
        self.app.jobs.request(self.session,dict(kind='knowledge',instruction='排队更新'),'second')
        self.provider.block_phase='event'
        cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
        try:
            self.assertTrue(self.provider.child_started.wait(10))
            self.assertEqual(self.app.jobs.get('second')['attempt'],0)
            self.assertEqual(self.app.jobs.get(first)['status'],'running')
        finally:self.provider.release.set()
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            state=self.app.jobs.get('second')
            if state['status'] in ('complete','failed'):break
            time.sleep(.1)
        self.assertEqual(state['status'],'complete',state)
        self.assertEqual(self.app.jobs.get(first)['status'],'complete')
        self.assertEqual(self.app.memory.read(('b','group','g'),'knowledge','scope')['revision'],1)
        stages=self.app.jobs.view(self.row['scope'])['jobs'][0]['stages'];self.assertEqual(stages[0]['outcome'],'no_change')

    def test_actual_late_child_write_rejected_after_generation_retirement(self):
        from DeepSeekRP.personaweaver.config_switch import reset_scope
        self.message();job=self.request();self.provider.block_phase='profile'
        worker=threading.Thread(target=self.app.jobs.run,args=(job,));worker.start()
        try:
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                state=self.app.jobs.get(job)
                if state['phase']=='profile':break
                time.sleep(.05)
            self.assertEqual(state['phase'],'profile')
            with self.app.db.transaction() as c:reset_scope(c,self.row['scope'],'synthetic_retirement')
        finally:self.provider.release.set();worker.join(20)
        self.assertFalse(worker.is_alive());self.assertEqual(self.app.jobs.get(job)['status'],'cancelled')
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],0)
        self.assertEqual(self.app.control.status()['deliveries'],[])

    def test_lost_fork_and_commit_receipts_reconcile_real_persistent_child(self):
        self.message();job=self.request();dsh=self.app.dsh;original=dsh.request;lost=[True]
        def request(method,**kwargs):
            result=original(method,**kwargs)
            if method=='fork_job' and lost[0]:lost[0]=False;raise TimeoutError('synthetic lost fork receipt')
            return result
        dsh.request=request
        self.app.jobs.run(job);first=self.app.jobs.get(job);self.assertEqual(first['status'],'failed')
        self.message('later text must not enter frozen branch')
        call=self.app.domain.call;dropped=[False]
        def lose_commit(session,method,args,operation):
            result=call(session,method,args,operation)
            if method in ('apply_event_memory','apply_profile_memory','apply_knowledge_memory') and not dropped[0]:dropped[0]=True;raise OSError('synthetic lost commit receipt')
            return result
        self.app.domain.call=lose_commit
        self.app.jobs.retry(job);self.app.jobs.run(job);state=self.app.jobs.get(job)
        self.assertEqual(state['status'],'complete',state);self.assertEqual(state['child_session'],first['child_session']);self.assertTrue(dropped[0])
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT count(*) FROM memory_changes').fetchone()[0],2)
        for request in self.provider.calls:
            if is_extraction(request):self.assertNotIn('later text must not enter',json.dumps(request))

    def test_old_parent_epoch_queued_job_restart_requires_explicit_reset(self):
        from DeepSeekRP.personaweaver.epoch_contract import ERROR
        from DeepSeekRP.personaweaver.admin_memory import maintain
        self.message();job=self.request();self.app.close()
        synthetic_old_contract(self.tmp.name,self.session)
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        count=len(self.provider.calls);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['error'],ERROR)
        self.assertEqual(len(self.provider.calls),count)
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='queued',text='must remain queued',segments=[]),'test')
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app._drain(self.row['scope'])
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute("SELECT status FROM inputs WHERE message_id='queued'").fetchone()[0],'queued')
        with self.assertRaisesRegex(Exception,ERROR):self.app.jobs.retry(job)
        self.assertEqual(len(self.provider.calls),count)
        result=maintain(self.app,dict(action='clear_context',bot_id='b',scope_type='group',scope_id='g',expected_generation=self.row['generation']))
        self.assertEqual(result['generation'],self.row['generation']+1)
        self.assertEqual(self.app.jobs.get(job)['status'],'cancelled')
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute("SELECT status FROM inputs WHERE message_id='queued'").fetchone()[0],'failed')
        self.message('explicit new epoch');self.assertGreater(len(self.provider.calls),count)

    def test_old_partial_child_epoch_cold_resume_fails_before_provider(self):
        from DeepSeekRP.personaweaver.epoch_contract import ERROR
        self.message();job=self.request();self.provider.fail_phase='knowledge';self.app.jobs.run(job)
        state=self.app.jobs.get(job);self.assertEqual(state['status'],'failed')
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)
        self.app.close();synthetic_old_contract(self.tmp.name,state['child_session'])
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.provider.fail_phase=None;count=len(self.provider.calls)
        self.app.jobs.retry(job);self.app.jobs.run(job)
        state=self.app.jobs.get(job);self.assertEqual(state['error'],ERROR,state)
        self.assertEqual(len(self.provider.calls),count)
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)
        self.assertEqual(self.app.memory.read(('b','group','g'),'knowledge','scope')['revision'],0)
        self.assertEqual(len(self.app.jobs.view(self.row['scope'])['jobs'][0]['commits']),1)

    def test_manual_during_initial_turn_waits_for_complete_boundary(self):
        entered,release=threading.Event(),threading.Event();original=JobProvider.do_POST
        def blocked(handler):entered.set();release.wait(15);return original(handler)
        errors=[]
        def run():
            try:self.message()
            except Exception as error:errors.append(error)
        with patch.object(JobProvider,'do_POST',blocked):
            worker=threading.Thread(target=run);worker.start()
            try:
                self.assertTrue(entered.wait(10));job=self.request()
                self.assertIsNone(self.app.jobs.get(job)['snapshot_cursor'])
            finally:release.set();worker.join(20)
        self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
        before=self.app.jobs.get(job);self.assertIsNotNone(before['snapshot_cursor'])
        self.app.dsh.close();self.app.opened.clear();self.app.jobs.run(job)
        after=self.app.jobs.get(job);self.assertEqual(after['status'],'complete',after)
        self.assertEqual(after['snapshot_cursor'],before['snapshot_cursor'])

    def test_manual_during_and_after_reminder_pins_complete_turn_and_cold_retry(self):
        self.message()
        entered,release=threading.Event(),threading.Event();original=JobProvider.do_POST;errors=[]
        def blocked(handler):entered.set();release.wait(15);return original(handler)
        def remind():
            try:self.app.dsh.request('remind',session=self.session,policy='require',ids=['m1'])
            except Exception as error:errors.append(error)
        with patch.object(JobProvider,'do_POST',blocked):
            worker=threading.Thread(target=remind);worker.start()
            try:
                self.assertTrue(entered.wait(10));job=self.request()
                ordinary=self.app.jobs.get(job)['snapshot_cursor'];self.assertIsNotNone(ordinary)
            finally:release.set();worker.join(20)
        self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
        self.assertEqual(self.app.jobs.get(job)['snapshot_cursor'],ordinary)
        self.app.jobs.request(self.session,dict(kind='all',instruction='after remind'),'after-remind',manual=True)
        reminder=self.app.jobs.get('after-remind')['snapshot_cursor'];self.assertGreater(reminder,ordinary)
        # A later human turn, a non-boundary cursor, and another input's complete end are not valid cuts.
        self.message('later human must not enter either job')
        later=self.app.dsh.request('diagnostics',session=self.session,cursor_only=True)['cursor']
        for cursor in (reminder-1,later):
            with self.assertRaises(RuntimeError):self.app.dsh.request('fork_job',session=self.session,child='invalid',input_seq=1,cursor=cursor,operation='after-remind')
        self.provider.fail_phase='knowledge';self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'failed')
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.provider.fail_phase=None;self.app.jobs.retry(job);self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete');self.assertEqual(self.app.jobs.get(job)['snapshot_cursor'],ordinary)
        self.app.jobs.run('after-remind');after=self.app.jobs.get('after-remind')
        self.assertEqual(after['status'],'complete',after);self.assertEqual(after['snapshot_cursor'],reminder)
        self.assertEqual(self.app.memory.read(('b','group','g'),'profile','p')['revision'],1)
        self.assertEqual(self.app.memory.read(('b','group','g'),'knowledge','scope')['revision'],1)
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],2)
        children=[r for r in self.provider.calls if is_extraction(r)]
        for request in children:self.assertNotIn('later human must not enter',json.dumps(request))
        def has_reminder(request):return any('unfulfilled_message_ids' in json.dumps(m) for m in request['input'])
        self.assertTrue(any(has_reminder(r) for r in children));self.assertTrue(any(not has_reminder(r) for r in children))

    def test_autonomous_request_inside_reminder_keeps_tool_turn_on_cold_fork(self):
        self.message();self.provider.request_job=True
        self.app.dsh.request('remind',session=self.session,policy='require',ids=['m1'])
        job=self.app.jobs.view(self.row['scope'])['jobs'][0]['operation_id']
        before=self.app.jobs.get(job);self.assertIsNotNone(before['snapshot_cursor'])
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app.jobs.run(job);after=self.app.jobs.get(job)
        self.assertEqual(after['status'],'complete',after);self.assertEqual(after['snapshot_cursor'],before['snapshot_cursor'])
        child=next(r for r in self.provider.calls if is_extraction(r))
        self.assertIn('unfulfilled_message_ids',json.dumps(child))
        outputs=[json.loads(m['output']) for m in child['input'] if m.get('type')=='function_call_output']
        self.assertTrue(any(o.get('job_id')==job for o in outputs))

    def test_t10_same_seven_names_old_parameters_cold_epoch_block(self):
        from pathlib import Path
        from DeepSeekRP.personaweaver.epoch_contract import ERROR
        self.message();job=self.request();self.app.dsh.close();self.app.opened.clear()
        changed=0
        for path in (Path(self.tmp.name)/'dsh'/'sessions').rglob('*.jsonl'):
            lines=[json.loads(line) for line in path.read_text().splitlines()]
            for event in lines:
                if event.get('type')!='request/header':continue
                tools=event['data']['header']['tools'];self.assertEqual(len(tools),10)
                for tool in tools:
                    if tool['name']=='apply_event_memory':tool['parameters']['properties']['value']['properties']['summary']['maxLength']=8001;changed+=1
            path.write_text(''.join(json.dumps(line,ensure_ascii=False)+'\n' for line in lines))
        self.assertGreater(changed,0);calls=len(self.provider.calls)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app.jobs.run(job);self.assertEqual(self.app.jobs.get(job)['error'],ERROR)
        self.assertEqual(len(self.provider.calls),calls)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='blocked',text='synthetic',segments=[]),'test')
        self.app._drain(self.row['scope']);self.assertEqual(len(self.provider.calls),calls)
        with self.assertRaises(Exception):self.app.jobs.retry(job)

    def test_split_tools_denials_visible_on_actual_wire_without_side_effects(self):
        def probe(body,task,position,name,args):
            calls=[m.get('name') for m in body['input'][position:] if m.get('type')=='function_call']
            if task is None:
                if 'apply_event_memory' not in calls:return 'apply_event_memory',dict(action='create',value=dict(summary='x',period_start='2026-01-01',period_end='2026-01-02'))
            elif task['phase']=='event':
                if 'apply_profile_memory' not in calls:return 'apply_profile_memory',dict(id='p',expected_revision=0,value={'entries':[]})
                if 'complete_memory_stage' in calls and 'apply_event_memory' not in calls:return 'apply_event_memory',dict(action='create',value=dict(summary='x',period_start='2026-01-01',period_end='2026-01-02'))
            return name,args
        self.provider.tool_probe=probe;self.message();job=self.request();self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        wire=json.dumps(self.provider.calls)
        for reason in ('actual_role=main actual_phase=none required_role=extract required_phase=event reason=main_session_cannot_write',
                       'actual_role=extract actual_phase=event required_role=extract required_phase=profile reason=phase_write_denied',
                       'actual_role=extract actual_phase=event required_role=extract required_phase=event reason=stage_closed'):
            self.assertIn(reason,wire)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM event_memories').fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM memory_changes WHERE kind='event'").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM extraction_commits WHERE phase='event'").fetchone()[0],0)
        expected=self.provider.calls[0]['tools'];self.assertEqual(len(expected),10)
        self.assertNotIn('apply_memory',[t['name'] for t in expected])
        for request in self.provider.calls:self.assertEqual(request['tools'],expected)

    def test_split_python_stale_binding_error_survives_ipc_into_wire(self):
        self.message();job=self.request();original=self.app.jobs._bound;denied=[]
        # Inject revocation at the Python authorization boundary only. The real IPC and dsh
        # continuation must carry the safe error, not replace it with HTTP 403 or success.
        def bound(c,job,enabled=True):
            import inspect
            if any(frame.function=='_tool' for frame in inspect.stack()) and job['phase']=='profile':
                frame=next(frame for frame in inspect.stack() if frame.function=='_tool')
                if frame.frame.f_locals.get('method')=='apply_profile_memory' and not denied:
                    denied.append(True)
                    c.execute('UPDATE scopes SET generation=generation+1 WHERE scope=?',(job['scope'],))
                    try:return original(c,job,enabled)
                    finally:c.execute('UPDATE scopes SET generation=generation-1 WHERE scope=?',(job['scope'],))
            return original(c,job,enabled)
        with patch.object(self.app.jobs,'_bound',side_effect=bound):self.app.jobs.run(job)
        self.assertTrue(denied)
        outputs=[m['output'] for r in self.provider.calls for m in r['input'] if m.get('type')=='function_call_output']
        self.assertTrue(any('actual_role=extract actual_phase=profile required_role=extract required_phase=profile reason=stale_job_binding' in value for value in outputs),outputs)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM person_profiles').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM memory_changes').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],0)
        self.assertNotEqual(self.app.jobs.get(job)['status'],'complete')

    def test_split_old_five_tool_job_cold_upgrade_blocked_before_provider(self):
        from DeepSeekRP.personaweaver.epoch_contract import ERROR
        self.message();job=self.request();calls=len(self.provider.calls)
        self.app.close();synthetic_old_contract(self.tmp.name,self.session,keep_completion=True)
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        self.app.jobs.run(job);self.assertEqual(self.app.jobs.get(job)['error'],ERROR)
        self.assertEqual(len(self.provider.calls),calls)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM memory_changes').fetchone()[0],0)

    def test_t11_three_concrete_writes_commit_on_actual_wire_and_survive_cold_restart(self):
        def probe(body,task,position,name,args):
            if not task or task['phase']!='event':return name,args
            calls=[m for m in body['input'][position:] if m.get('type')=='function_call']
            names=[m['name'] for m in calls]
            if 'read_memory' not in names:return 'read_memory',dict(kind='event',id='e')
            if 'apply_event_memory' not in names:
                return 'apply_event_memory',dict(action='create',value=dict(summary='合成群活动',period_start='2026-01-01',period_end='2026-01-02',participants=['p']))
            if 'complete_memory_stage' not in names:return 'complete_memory_stage',dict(outcome='committed')
            return None,None
        self.provider.tool_probe=probe;self.message();job=self.request();self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        first=self.provider.calls[0]
        for request in self.provider.calls:
            self.assertEqual(request['tools'],first['tools']);self.assertEqual(request['model'],first['model'])
            self.assertEqual([m for m in request['input'] if m.get('role') in ('system','developer')],
                             [m for m in first['input'] if m.get('role') in ('system','developer')])
        names={m['name'] for r in self.provider.calls for m in r['input'] if m.get('type')=='function_call'}
        self.assertTrue({'apply_event_memory','apply_profile_memory','apply_knowledge_memory'}<=names)
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        event_id=self.app.memory.list(('b','group','g'),'event')[0]['event_id']
        for kind,target in [('event',event_id),('profile','p'),('knowledge','scope')]:
            self.assertEqual(self.app.memory.read(('b','group','g'),kind,target)['revision'],1)
        before=len(self.provider.calls);self.app.jobs.run(job)
        self.assertEqual(len(self.provider.calls),before)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM extraction_commits').fetchone()[0],3)
            self.assertEqual(c.execute('SELECT count(*) FROM memory_changes').fetchone()[0],3)
