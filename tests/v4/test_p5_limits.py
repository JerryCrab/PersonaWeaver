"""T17 预算/原图/长流：只用合成本机HTTP，不联系真实Provider。"""
import asyncio
import base64
import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from DeepSeekRP.personaweaver.config import DEFAULT,validate,ConfigService
from DeepSeekRP.personaweaver.budgets import hard,reserve,MIB
from DeepSeekRP.personaweaver.media import prepare
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.tests.v4.test_runtime import NODE
from DeepSeekRP.tests.v4 import test_p3_runtime as p3

class ConfigurationLimitsTests(unittest.TestCase):
 def test_model_stage_and_transport_bounds_and_legacy_upgrade(self):
  self.assertEqual(validate(copy.deepcopy(DEFAULT))['model']['context_window'],1048576)
  self.assertEqual((hard(DEFAULT),reserve(DEFAULT)),(235929,40960))
  for change in (lambda v:v['execution'].update(extract_output_tokens=65537),lambda v:v['model'].update(context_window=10000),lambda v:v['media'].update(single_image_bytes=32*MIB+1),lambda v:v['media'].update(request_body_bytes=48*MIB+1),lambda v:v['transport'].update(ipc_max_bytes=4*MIB),lambda v:v['media'].update(message_image_bytes=32*MIB)):
   cfg=copy.deepcopy(DEFAULT);change(cfg)
   with self.assertRaises(ValueError):validate(cfg)
  with tempfile.TemporaryDirectory() as tmp:
   old=copy.deepcopy(DEFAULT)
   for key in ('execution','media','transport'):old.pop(key)
   old['model'].pop('max_output_tokens');old['rotation'].pop('target_tokens');old['model'].update(context_window=320000,max_tokens=1600)
   path=Path(tmp)/'config.json';path.write_text(json.dumps(old));original=path.read_bytes()
   loaded=ConfigService(path).get();self.assertEqual(path.read_bytes(),original)
   self.assertEqual(loaded['model']['max_tokens'],1600);self.assertEqual(loaded['rotation']['target_tokens'],320000)
   self.assertEqual(loaded['execution']['extract_output_tokens'],1600)
   self.assertEqual(loaded['execution']['summary_output_tokens'],1600)
 def test_original_media_bytes_and_download_timeout(self):
  png=Path('agent_runtime/tests/synthetic.png').read_bytes()
  limits=dict(DEFAULT['media'],single_image_bytes=len(png),message_image_bytes=2*len(png))
  msg={'segments':[{'type':'image','inline':base64.b64encode(png).decode()}]*2}
  self.assertEqual(base64.b64decode(prepare(msg,limits)['segments'][1]['inline']),png)
  with self.assertRaisesRegex(ValueError,'byte_budget'):prepare({'segments':msg['segments']*2},limits)
  limits['single_image_bytes']-=1
  with self.assertRaisesRegex(ValueError,'byte_budget'):prepare(msg,limits)
  with patch('DeepSeekRP.personaweaver.media.urlopen') as url:
   url.return_value.__enter__.return_value.read.return_value=png
   prepare({'segments':[{'type':'image','data':{'url':'http://127.0.0.1:1/synthetic'}}]})
   self.assertEqual(url.call_args.kwargs['timeout'],30)
 def test_soft_hard_target_independent_of_model_window(self):
  with tempfile.TemporaryDirectory() as tmp:
   app=Application(tmp)
   try:
    row=app.control.configure_scope('b','group','g','test',True)
    with patch.object(app.rotations,'trigger') as trigger:
     metric=lambda n:dict(measurement={'totalTokens':n},media={'count':0,'bytes':0})
     self.assertIsNone(app.rotations.pressure(row,metric(10000)));trigger.assert_not_called()
     self.assertIsNone(app.rotations.pressure(row,metric(160000)));trigger.assert_called_once()
     self.assertEqual(app.rotations.pressure(row,metric(200000)),'hard_watermark')
   finally:app.close()

class StageLimitsTests(p3.P3RuntimeTests):
 def test_actual_stage_output_fields_and_original_gif_cold(self):
  self.message()
  self.assertEqual(self.provider.calls[-1]['max_output_tokens'],8192)
  def probe(body,task,pos,name,args):
   last=next((m for m in reversed(body['input']) if m.get('role')=='user'),{})
   if 'summary_task' in json.dumps(last):self.provider.response_text='合成总结';return None,None
   return name,args
  self.provider.tool_probe=probe
  job=self.app.rotations.trigger(self.session);self.app.jobs.run(job)
  self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
  seen=set()
  for body in self.provider.calls:
   last=next((m for m in reversed(body['input']) if m.get('role')=='user'),{})
   text=json.dumps(last)
   if 'summary_task' in text:self.assertEqual(body['max_output_tokens'],16384);seen.add('summary')
   elif 'extraction_task' in text:self.assertEqual(body['max_output_tokens'],32768);seen.add('extract')
  self.assertEqual(seen,{'extract','summary'})
  self.app.rotations.run(job);self.session=self.app.control.scope(self.row['scope'])['session_id']
  # GIF 原先会被上游归一化；现在原图字节在持久/冷恢复及真实HTTP保持一致。
  gif='R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'
  self.provider.tool_probe=None
  self.i+=1;self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=f'm{self.i}',text='gif',segments=[dict(type='image',mime='image/gif',inline=gif)]),'test')
  self.app._drain(self.row['scope'])
  self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
  self.app.close();self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close);self.message('cold gif')
  images=[b for m in self.provider.calls[-1]['input'] for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='input_image']
  self.assertEqual(images[-1]['image_url'],'data:image/gif;base64,'+gif)

 def test_large_original_crosses_old_ipc_limit_and_retains_bytes(self):
  raw=Path('agent_runtime/tests/synthetic.png').read_bytes()+bytes(13*MIB)
  encoded=base64.b64encode(raw).decode()
  self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='large',text='large original',segments=[dict(type='image',mime='image/png',inline=encoded)]),'test')
  self.app._drain(self.row['scope'])
  self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
  images=[b for m in self.provider.calls[-1]['input'] for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='input_image']
  self.assertEqual(images[-1]['image_url'],'data:image/png;base64,'+encoded)
for name in dir(p3.P3RuntimeTests):
 if name.startswith('test_'):setattr(StageLimitsTests,name,None)

class SlowProvider(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.server.calls.append(body)
  self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
  def event(value):self.wfile.write(('data: '+json.dumps(value)+'\n\n').encode());self.wfile.flush()
  if getattr(self.server,'send_first',False) and len(self.server.calls)==1:
   item={'type':'function_call','id':'fc','call_id':'synthetic-once','name':'send_group_message','arguments':json.dumps({'text':'synthetic send','responding_to_ids':['m1']})}
   try:
    event({'type':'response.created','response':{'id':'r'}});event({'type':'response.output_item.added','output_index':0,'item':item});event({'type':'response.output_item.done','output_index':0,'item':item});event({'type':'response.completed','response':{'id':'r','status':'completed','output':[item],'usage':{'input_tokens':10,'output_tokens':2,'total_tokens':12}}})
   except (BrokenPipeError,ConnectionResetError):pass
   return
  item={'type':'message','id':'msg','role':'assistant','content':[{'type':'output_text','text':'synthetic','annotations':[]}]}
  try:
   event({'type':'response.created','response':{'id':'r'}})
   event({'type':'response.output_item.added','output_index':0,'item':dict(item,content=[])})
   event({'type':'response.content_part.added','output_index':0,'content_index':0,'part':{'type':'output_text','text':'','annotations':[]}})
   for _ in range(self.server.steps):
    time.sleep(self.server.delay)
    event({'type':'response.output_text.delta','output_index':0,'content_index':0,'delta':'x'})
   event({'type':'response.output_item.done','output_index':0,'item':item})
   event({'type':'response.completed','response':{'id':'r','status':'completed','output':[item],'usage':{'input_tokens':10,'output_tokens':2,'total_tokens':12}}})
  except (BrokenPipeError,ConnectionResetError):pass

class DeadlineTests(unittest.TestCase):
 def run_case(self,delay,steps,deadline,expected,send=False,short_rpc=False,send_delay=0,cancel_grace=1):
  with tempfile.TemporaryDirectory() as tmp,patch.dict('os.environ',{'PW_TEST_KEY':'synthetic'}),patch.object(Application,'_schedule',lambda self:None):
   provider=ThreadingHTTPServer(('127.0.0.1',0),SlowProvider);provider.calls=[];provider.delay=delay;provider.steps=steps;provider.send_first=send
   thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start();app=Application(tmp,NODE)
   try:
    cfg=app.config.snapshot();v=cfg['value'];v['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic')
    v['execution'].update(stream_idle_seconds=1,chat_deadline_seconds=deadline,extract_deadline_seconds=deadline,summary_deadline_seconds=deadline,cancel_grace_seconds=cancel_grace)
    v['enabled']=send
    app.config.update(v,cfg['revision']);row=app.control.configure_scope('b','group','g','napcat' if send else 'test',True)
    sends=[];send_finished=threading.Event()
    if send:
     class SyntheticAdapter:
      async def send(self,scope,args,operation):
       sends.append(operation);await asyncio.sleep(send_delay);send_finished.set();return {'status':'unknown'}
      async def close(self):pass
     app.napcat=SyntheticAdapter()
    seq=app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='m1',text='synthetic',segments=[]),row['adapter'])['seq']
    start=time.monotonic()
    if short_rpc:
     worker=threading.Thread(target=app._drain,args=(row['scope'],));worker.start()
     end=time.monotonic()+10
     while not provider.calls and time.monotonic()<end:time.sleep(.01)
     self.assertTrue(provider.calls)
     with app.dsh.lock:ident=next(iter(app.dsh.pending))
     self.assertEqual(app.dsh.request('request_status',request_id=ident)['status'],'running')
     with self.assertRaises(TimeoutError):app.dsh.request('context',timeout=.05,session=row['session_id'])
     self.assertIsNone(app.dsh.process.poll());worker.join(10);self.assertFalse(worker.is_alive())
    else:app._drain(row['scope'])
    elapsed=time.monotonic()-start
    with app.db.transaction(read_only=True) as db:state=dict(db.execute('SELECT * FROM inputs WHERE seq=?',(seq,)).fetchone())
    if send_delay:self.assertTrue(send_finished.is_set(),'scope ownership released before domain tool settled')
    if 0<send_delay<5:self.assertIsNone(app.dsh.process.poll(),'cooperative cancellation must not kill the driver')
    self.assertEqual(state['status'],expected,state);self.assertLess(elapsed,20)
    self.assertEqual(len(provider.calls),2 if send and not send_delay else 1)
    if expected!='complete':
     self.assertEqual(state['error'],'dsh_deadline_cancelled_or_process_exited' if send_delay>=5 else 'model_task_deadline' if deadline==1 else 'model_stream_idle_timeout')
     if send_delay>=5:
      from urllib.request import Request,urlopen
      from urllib.error import HTTPError
      self.assertIsNotNone(app.dsh.process.poll())
      stale=Request(app.domain.url,data=json.dumps({'version':1,'session':row['session_id'],'method':'recall_check','args':{},'operation_id':'late'}).encode(),headers={'Authorization':'Bearer '+app.dsh.domain_token,'Content-Type':'application/json'})
      with self.assertRaises(HTTPError) as denied:urlopen(stale)
      self.assertEqual(denied.exception.code,403)
     # 取消完成后恢复本体，不自动重放已不确定输入。
     if send:
      self.assertEqual(len(sends),1)
      with app.db.transaction(read_only=True) as db:self.assertEqual(db.execute('SELECT status FROM deliveries').fetchone()[0],'unknown')
     app.close();app=Application(tmp,NODE);app._drain(row['scope']);self.assertEqual(len(provider.calls),2 if send and not send_delay else 1)
     if send:
      with app.db.transaction(read_only=True) as db:self.assertEqual(db.execute('SELECT count(*) FROM deliveries').fetchone()[0],1)
   finally:app.close();provider.shutdown();provider.server_close();thread.join()
 def test_short_rpc_queued_timeout_cannot_cancel_running_model(self):self.run_case(.3,7,5,'complete',short_rpc=True)
 def test_progressing_stream_exceeds_idle_interval(self):self.run_case(.3,7,5,'complete')
 def test_idle_aborts_without_automatic_replay_on_cold_start(self):self.run_case(2,1,5,'uncertain')
 def test_total_deadline_even_with_progress(self):self.run_case(.2,20,1,'uncertain')

 def test_forced_exit_drains_domain_and_fences_late_requests(self):self.run_case(.2,20,1,'uncertain',send=True,send_delay=5)
 def test_cancel_during_tool_waits_for_domain_settlement(self):
  # Keep the model deadline at 1s, but allow cold driver dispatch and the 1.5s
  # domain operation to settle before the independent host RPC fallback.
  # The forced-exit test above deliberately retains its 1s cancellation grace.
  self.run_case(.2,20,1,'uncertain',send=True,send_delay=1.5,cancel_grace=5)
 def test_idle_after_tool_send_preserves_unknown_and_no_replay(self):self.run_case(2,1,5,'uncertain',send=True)

class TransportTests(unittest.IsolatedAsyncioTestCase):
 async def test_real_host_ws_over_old_four_mib_limit(self):
  import websockets
  from DeepSeekRP.personaweaver.host import HostServer
  accepted=[]
  def accept(message,adapter):accepted.append((len(message['text']),adapter));return {'seq':1}
  host=HostServer(0,'synthetic',accept);await host.start()
  try:
   async with websockets.connect(f'ws://127.0.0.1:{host.port}',max_size=64*MIB) as ws:
    await ws.send(json.dumps({'version':1,'bot_id':'b','token':'synthetic'}));hello=json.loads(await ws.recv())
    await ws.send(json.dumps({'type':'input','version':1,'generation':hello['generation'],'id':'large','message':{'bot_id':'b','text':'x'*(5*MIB)}}))
    for _ in range(50):
     if accepted:break
     await asyncio.sleep(.02)
    self.assertEqual(accepted,[(5*MIB,'olivos')])
  finally:await host.close()
