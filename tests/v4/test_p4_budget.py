"""逐步骤预算：真实 dsh/Responses 与本机 OneBot；仅故障边界注入。"""
import asyncio
import base64
import json
from pathlib import Path
import threading
from unittest.mock import patch
from DeepSeekRP.tests.v4 import test_p4_runtime as p4
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.tests.v4.test_runtime import NODE
from DeepSeekRP.adapters.napcat.client import NapCatClient
import websockets


class BudgetTests(p4.RotationTests):
    def setUp(self):
        scheduler=patch.object(Application,'_schedule',lambda self:None)
        scheduler.start();self.addCleanup(scheduler.stop)
        super().setUp()

    def enqueue(self,text='预算输入',images=0,require=True):
        self.i+=1
        png=Path('agent_runtime/tests/synthetic.png').read_bytes()
        data=dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=f'm{self.i}',text=text,
                  mentions=['b'] if require else [],segments=[{'type':'image','inline':base64.b64encode(png).decode(),'mime':'image/png'} for _ in range(images)])
        return self.app.control.accept(data,self.row['adapter'])['seq']

    def state(self,seq):
        with self.app.db.transaction(read_only=True) as c:
            row=dict(c.execute('SELECT * FROM inputs WHERE seq=?',(seq,)).fetchone())
            obligation=c.execute('SELECT * FROM obligations WHERE scope=? AND message_id=?',(row['scope'],row['message_id'])).fetchone()
            continuation=c.execute('SELECT * FROM input_continuations WHERE input_seq=?',(seq,)).fetchone()
            return row,dict(obligation) if obligation else None,dict(continuation) if continuation else None

    def restart(self):
        self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)

    def local_platform(self,unknown=False):
        self.sent=[];loop=asyncio.new_event_loop();thread=threading.Thread(target=loop.run_forever,daemon=True);thread.start()
        async def handler(ws):
            async for raw in ws:
                value=json.loads(raw);self.sent.append(value)
                if unknown:await ws.close();break
                await ws.send(json.dumps({'echo':value['echo'],'status':'ok','retcode':0,'data':{'message_id':'platform-'+str(len(self.sent))}}))
        async def start():return await websockets.serve(handler,'127.0.0.1',0)
        server=asyncio.run_coroutine_threadsafe(start(),loop).result(10)
        async def stop():server.close();await server.wait_closed()
        def cleanup():
            asyncio.run_coroutine_threadsafe(stop(),loop).result(10);loop.call_soon_threadsafe(loop.stop);thread.join();loop.close()
        self.addCleanup(cleanup)
        self.platform_url=f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}'
        self.connect_platform()

    def connect_platform(self):
        async def connect():
            self.app.napcat=NapCatClient(dict(url=self.platform_url,bot_id='b'),'',lambda *args:None)
            self.app.network_tasks.append(asyncio.create_task(self.app.napcat.run()))
            for _ in range(200):
                if self.app.napcat.socket:return
                await asyncio.sleep(.01)
            raise AssertionError('local adapter did not connect')
        asyncio.run_coroutine_threadsafe(connect(),self.app.loop).result(10)

    def send_then_pause(self,unknown=False,reminder=False):
        self.summary_provider();base=self.provider.tool_probe
        self.provider.response_text='A'*60000;self.message('合成S');self.provider.response_text='内部回应'
        old=self.session;job=self.app.rotations.trigger(old)
        self.row=self.app.control.configure_scope('b','group','g','napcat',True)
        cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
        self.local_platform(unknown)
        def probe(body,task,pos,name,args):
            if task:return base(body,task,pos,name,args)
            has_reminder='unfulfilled_message_ids' in json.dumps(body['input'])
            if (not reminder or has_reminder) and not any(m.get('name')=='send_group_message' for m in body['input']):
                return 'send_group_message',{'text':'只发送一次，无可选关联参数'}
            return None,None
        self.provider.tool_probe=probe;original=self.app.domain.call
        def domain(session,method,args,operation):
            result=original(session,method,args,operation)
            if session==old and method=='send_group_message':return dict(result,synthetic_padding='B'*40000)
            return result
        self.app.domain.call=domain
        seq=self.enqueue();before=len(self.provider.calls);self.app._drain(self.row['scope']);self.app.domain.call=original
        self.assertEqual(len(self.provider.calls),before+(2 if reminder else 1));self.assertEqual(len(self.sent),1)
        item,obligation,continuation=self.state(seq)
        self.assertEqual(item['status'],'queued');self.assertIsNotNone(continuation)
        self.assertEqual(obligation['status'],'unknown' if unknown else 'confirmed')
        self.assertEqual(obligation['reminders'],1 if reminder else 0)
        # 杀死真正 Node 子进程，再重新装配 Python 服务；预算日志必须已经 flush。
        self.app.dsh.process.kill();self.app.dsh.process.wait();self.restart();self.connect_platform()
        self.assertEqual(self.state(seq)[1]['status'],obligation['status'])
        self.app.jobs.run(job);self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        class ProcessCrash(BaseException):pass
        if not reminder:
            if not unknown:
                original_request=self.app.dsh.request
                def die_before_cas(method,**kwargs):
                    value=original_request(method,**kwargs)
                    if method=='verify_seed':
                        self.app.dsh.process.kill();self.app.dsh.process.wait();raise ProcessCrash()
                    return value
                with patch.object(self.app.dsh,'request',side_effect=die_before_cas):
                    with self.assertRaises(ProcessCrash):self.app.rotations.run(job)
                self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],old)
            else:
                from contextlib import contextmanager
                transaction=self.app.db.transaction
                @contextmanager
                def die_after_cas(*args,**kwargs):
                    with transaction(*args,**kwargs) as c:yield c
                    if not kwargs.get('read_only'):
                        with transaction(read_only=True) as c:done=c.execute("SELECT 1 FROM rotations WHERE job_id=? AND status='complete'",(job,)).fetchone()
                        if done:
                            self.app.dsh.process.kill();self.app.dsh.process.wait();raise ProcessCrash()
                with patch.object(self.app.db,'transaction',side_effect=die_after_cas):
                    with self.assertRaises(ProcessCrash):self.app.rotations.run(job)
                self.assertNotEqual(self.app.control.scope(self.row['scope'])['session_id'],old)
            self.restart();self.connect_platform()
        before=len(self.provider.calls);self.app.rotations.run(job);self.assertEqual(len(self.provider.calls),before)
        self.session=self.app.control.scope(self.row['scope'])['session_id']
        if self.session not in self.app.opened:
            self.app._ensure_dsh().request('open',session=self.session,resume=True);self.app.opened.add(self.session)
        verified=self.app.dsh.request('verify_seed',session=self.session);self.assertEqual(len(verified['surfaceHash']),64)
        self.app._drain(self.row['scope']);self.assertEqual(self.state(seq)[0]['status'],'complete');self.assertIsNone(self.state(seq)[2])
        self.assertEqual(self.state(seq)[1]['status'],obligation['status']);self.assertEqual(self.state(seq)[1]['reminders'],obligation['reminders'])
        wire=self.provider.calls[-1];calls=[m['call_id'] for m in wire['input'] if m.get('type')=='function_call'];results=[m['call_id'] for m in wire['input'] if m.get('type')=='function_call_output']
        self.assertEqual(calls,results);self.assertEqual(sum(m.get('name')=='send_group_message' for m in wire['input']),1)
        metrics=self.app.dsh.request('context',session=self.session,metadata_only=True)
        cfg=self.app.config.get();self.assertLessEqual(metrics['measurement']['totalTokens']+cfg['model']['max_tokens'],cfg['model']['context_window']*cfg['rotation']['hard_percent']/100)
        self.assertEqual(sum(p4.typed_message(m,{'continuation'}) for m in wire['input']),1);self.assertNotIn('A'*1000,json.dumps(wire));self.assertEqual(len(self.sent),1)
        count=len(self.provider.calls);self.app._drain(self.row['scope']);self.assertEqual(len(self.provider.calls),count);self.assertEqual(len(self.sent),1)
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT status FROM deliveries').fetchone()[0],'unknown' if unknown else 'confirmed')
        # 原预算 turn 保留 blocked，不伪标 completed。
        events=[]
        for file in (Path(self.tmp.name)/'dsh'/'sessions').rglob('*.jsonl'):
            lines=[json.loads(v) for v in file.read_text().splitlines()]
            if lines and lines[0].get('id')==old:events=lines
        self.assertTrue(any(e.get('type')=='turn/end' and e['data']['reason']['kind']=='blocked' for e in events))

    def test_confirmed_send_then_budget_reject_cold_no_replay(self):self.send_then_pause()
    def test_unknown_send_then_budget_reject_cold_no_replay(self):self.send_then_pause(unknown=True)
    def test_reminder_send_then_budget_reject_cold_no_replay(self):self.send_then_pause(reminder=True)

    def test_crash_between_rotation_acceptance_and_pause_commit_is_not_requeued(self):
        self.summary_provider();base=self.provider.tool_probe;self.message('完整S')
        armed=False;original=self.app.domain.call;trigger=self.app.rotations.trigger
        class ProcessCrash(BaseException):pass
        def probe(body,task,pos,name,args):
            return base(body,task,pos,name,args) if task else ('read_memory',{'kind':'knowledge','id':'scope'})
        self.provider.tool_probe=probe
        def domain(session,method,args,operation):
            nonlocal armed
            value=original(session,method,args,operation)
            if method=='read_memory':armed=True;return dict(value,synthetic_padding='X'*120000)
            return value
        def crash(session):
            job=trigger(session)
            if armed:
                self.app.dsh.process.kill();self.app.dsh.process.wait();raise ProcessCrash()
            return job
        self.app.domain.call=domain;seq=self.enqueue()
        with patch.object(self.app.rotations,'trigger',side_effect=crash):
            with self.assertRaises(ProcessCrash):self.app._drain(self.row['scope'])
        self.assertEqual(self.state(seq)[0]['status'],'running')
        before=len(self.provider.calls);self.restart()
        self.assertEqual((self.state(seq)[0]['status'],self.state(seq)[0]['error']),('uncertain','process_interrupted'))
        self.assertEqual(self.state(seq)[1]['status'],'unknown');self.assertIsNone(self.state(seq)[2])
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM rotations').fetchone()[0],1)
        self.app._drain(self.row['scope']);self.assertEqual(len(self.provider.calls),before)

    def test_oversized_tool_tail_rejects_candidate_without_replay(self):
        self.summary_provider();base=self.provider.tool_probe
        self.message('有效S');old=self.session;job=self.app.rotations.trigger(old)
        def probe(body,task,pos,name,args):
            if task:return base(body,task,pos,name,args)
            return 'read_memory',{'kind':'knowledge','id':'scope'}
        self.provider.tool_probe=probe;original=self.app.domain.call
        def domain(session,method,args,operation):
            value=original(session,method,args,operation)
            return dict(value,synthetic_padding='X'*120000) if session==old and method=='read_memory' else value
        self.app.domain.call=domain;seq=self.enqueue();self.app._drain(self.row['scope']);self.app.domain.call=original
        self.assertEqual(self.state(seq)[0]['status'],'queued');self.assertEqual(self.state(seq)[1]['status'],'pending')
        self.app.jobs.run(job);self.assertEqual(self.app.jobs.get(job)['status'],'complete')
        with self.assertRaises(RuntimeError):self.app.rotations.run(job)
        self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],old)
        with self.app.db.transaction(read_only=True) as c:
            task=dict(c.execute('SELECT * FROM rotations WHERE job_id=?',(job,)).fetchone())
            self.assertEqual(task['status'],'failed');self.assertEqual(task['error'],'candidate_budget_exceeded')
        before=len(self.provider.calls);self.restart();self.app.rotations.run(job);self.app._drain(self.row['scope'])
        self.assertEqual(len(self.provider.calls),before);self.assertEqual(self.state(seq)[0]['status'],'queued')
        self.assertEqual(self.state(seq)[1]['status'],'pending');self.assertIsNotNone(self.state(seq)[2])

    def test_first_turn_executed_without_complete_snapshot_stops_durably(self):
        self.provider.tool_probe=lambda *args:('read_memory',{'kind':'knowledge','id':'scope'})
        seq=self.enqueue();self.app._ensure_dsh();original=self.app.domain.call
        def domain(session,method,args,operation):
            value=original(session,method,args,operation)
            return dict(value,synthetic_padding='X'*120000) if method=='read_memory' else value
        self.app.domain.call=domain;self.app._drain(self.row['scope']);self.app.domain.call=original
        item,obligation,continuation=self.state(seq)
        self.assertEqual((item['status'],item['error']),('uncertain','budget_no_snapshot_manual_reset'))
        self.assertEqual(continuation['status'],'manual_reset_required');self.assertEqual(obligation['status'],'pending')
        self.assertEqual(len(self.provider.calls),1)
        self.restart();self.app._drain(self.row['scope']);self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(self.state(seq)[2]['status'],'manual_reset_required')
        from DeepSeekRP.personaweaver.admin_memory import maintain
        maintain(self.app,dict(action='clear_context',bot_id='b',scope_type='group',scope_id='g',expected_generation=self.row['generation']))
        self.assertEqual(self.state(seq)[0]['status'],'failed');self.assertEqual(self.state(seq)[2]['status'],'cancelled')
        self.assertEqual(self.state(seq)[1]['status'],'forbidden')
        self.provider.tool_probe=None;self.session=self.app.control.scope(self.row['scope'])['session_id'];self.message('人工确认重置后新输入')
        self.assertEqual(len(self.provider.calls),2)

    def test_first_coordinator_budget_rejection_preserves_small_input_obligation(self):
        cfg=self.app.config.snapshot();cfg['value']['model'].update(context_window=2048,max_tokens=512)
        cfg['value']['execution'].update(extract_output_tokens=512,summary_output_tokens=512);cfg['value']['rotation']['reserve_tokens']=256;self.app.config.update(cfg['value'],cfg['revision'])
        seq=self.enqueue(text='小输入');self.app._drain(self.row['scope'])
        item,obligation,continuation=self.state(seq)
        self.assertEqual((item['status'],item['error']),('uncertain','budget_no_snapshot_manual_reset'))
        self.assertEqual(obligation['status'],'pending');self.assertIsNone(continuation);self.assertEqual(self.provider.calls,[])
        self.restart();self.app._drain(self.row['scope']);self.assertEqual(self.provider.calls,[])
        self.assertEqual(self.state(seq)[1]['status'],'pending')

    def test_unadmitted_image_limit_no_snapshot_is_explicit_not_retried(self):
        cfg=self.app.config.snapshot();cfg['value']['rotation']['media_count']=1;self.app.config.update(cfg['value'],cfg['revision'])
        seq=self.enqueue(images=2)
        # 绕过协调器粗预算以故障注入最终 Node 闸门，网络/媒体/dsh路径不替换。
        original=self.app.rotations.pressure
        def coarse(*args,**kwargs):original(*args,**kwargs);return None
        with patch.object(self.app.rotations,'pressure',side_effect=coarse):self.app._drain(self.row['scope'])
        self.assertEqual(self.provider.calls,[])
        item,obligation,continuation=self.state(seq)
        self.assertEqual((item['status'],item['error']),('uncertain','budget_no_snapshot_manual_reset'))
        self.assertEqual(obligation['status'],'pending');self.assertIsNone(continuation)
        self.restart();self.app._ensure_dsh().request('open',session=self.session,resume=True);self.app.opened.add(self.session)
        self.app._drain(self.row['scope']);self.assertEqual(self.provider.calls,[])
        self.assertEqual(self.state(seq)[1]['status'],'pending')

    def test_unadmitted_input_after_s_requeues_without_duplicate_images(self):
        self.summary_provider();cfg=self.app.config.snapshot();cfg['value']['rotation']['media_count']=1;self.app.config.update(cfg['value'],cfg['revision'])
        first=self.enqueue(images=1,require=False);self.app._drain(self.row['scope']);self.assertEqual(self.state(first)[0]['status'],'complete')
        job=self.app.rotations.trigger(self.session);seq=self.enqueue(images=1);before=len(self.provider.calls)
        original=self.app.rotations.pressure
        def coarse(*args,**kwargs):original(*args,**kwargs);return None
        with patch.object(self.app.rotations,'pressure',side_effect=coarse):self.app._drain(self.row['scope'])
        self.assertEqual(len(self.provider.calls),before)
        self.assertEqual(self.state(seq)[0]['error'],'hard_watermark_unadmitted');self.assertIsNone(self.state(seq)[2])
        self.assertEqual(self.state(seq)[1]['status'],'pending')
        self.restart();self.assertEqual((self.state(seq)[1]['status'],self.state(seq)[1]['reminders']),('pending',0))
        self.app.jobs.run(job);self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job));self.app.rotations.run(job)
        self.session=self.app.control.scope(self.row['scope'])['session_id'];self.app._drain(self.row['scope'])
        self.assertEqual(self.state(seq)[0]['status'],'complete')
        wire=self.provider.calls[-1];images=[b for m in wire['input'] for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='input_image']
        self.assertEqual(len(images),1)
        # 系统协议解释continuation类型；这里只检查实际通知，不能全文搜索。
        self.assertFalse(any(p4.typed_message(m,{'continuation'}) for m in wire['input']))
        count=len(self.provider.calls);self.app._drain(self.row['scope']);self.assertEqual(len(self.provider.calls),count)

for _name in dir(p4.RotationTests):
    if _name.startswith('test_'):setattr(BudgetTests,_name,None)
