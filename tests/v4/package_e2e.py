"""最终解包制品 + CLI 进程 + 真实本机 HTTP/WS。端点为合成服务，不宣称真实 QQ。"""
import asyncio
import base64
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import websockets

ROOT=Path(__file__).resolve().parents[2]
NODE=os.environ.get('PW_TEST_NODE', 'node')
PNG=base64.b64encode((ROOT/'agent_runtime/tests/synthetic.png').read_bytes()).decode()
class Provider(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.server.calls.append(body)
  if not body.get('stream'):
   value={'object':'response','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'OK'}]}]};data=json.dumps(value).encode();self.send_response(200);self.end_headers();self.wfile.write(data);return
  outputs=[v for v in body['input'] if v.get('type')=='function_call_output']
  if not outputs:item={'type':'function_call','id':'fc1','call_id':'call1','name':'send_group_message','arguments':json.dumps({'text':'packaged synthetic delivery','responding_to_ids':['m1']})}
  else:item={'type':'message','id':'msg1','role':'assistant','content':[{'type':'output_text','text':'internal packaged result','annotations':[]}]}
  events=[{'type':'response.created','response':{'id':'r'}},{'type':'response.output_item.added','output_index':0,'item':item},{'type':'response.output_item.done','output_index':0,'item':item},{'type':'response.completed','response':{'id':'r','status':'completed','output':[item],'usage':{'input_tokens':20,'output_tokens':4,'total_tokens':24}}}]
  self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(''.join('data: '+json.dumps(e)+'\n\n' for e in events).encode())

def port():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def until(fn,seconds=40):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  try:
   value=fn()
   if value:return value
  except (OSError,KeyError):pass
  time.sleep(.1)
 raise AssertionError('deadline')

with tempfile.TemporaryDirectory(prefix='pw-p5-package-') as tmp:
 root=Path(tmp)
 with zipfile.ZipFile(Path(os.environ.get('PW_ARTIFACT_DIR', ROOT/'dist'))/'personaweaver-core.zip') as z:z.extractall(root/'release')
 package=root/'release/DeepSeekRP';sys.path.insert(0,str(package.parent))
 from DeepSeekRP.adapters.olivos.thin import ThinBridge
 from DeepSeekRP.personaweaver.release import snapshot,restore,hashes
 assert Path(sys.modules['DeepSeekRP'].__file__).resolve().is_relative_to(package)
 env=dict(os.environ,PYTHONPATH=str(package.parent),DSH_SOURCE=os.environ.get('DSH_SOURCE',str(ROOT.parent/'.deps/deepseek-harness')),PW_MODEL_KEY='synthetic',PW_BRIDGE_TOKEN='synthetic-bridge',PW_NAPCAT_TOKEN='synthetic-napcat')
 subprocess.run([NODE,str(package/'agent_runtime/scripts/setup-production.mjs')],env=env,check=True,stdout=subprocess.DEVNULL)
 provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];threading.Thread(target=provider.serve_forever,daemon=True).start()
 loop=asyncio.new_event_loop();threading.Thread(target=loop.run_forever,daemon=True).start();sends=[];clients=[]
 async def onebot(ws):
  assert ws.request.headers.get('Authorization')=='Bearer synthetic-napcat';clients.append(ws)
  async for raw in ws:
   data=json.loads(raw);sends.append(data);await ws.send(json.dumps({'echo':data['echo'],'status':'ok','retcode':0,'data':{'message_id':'sent1'}}))
 async def listen():return await websockets.serve(onebot,'127.0.0.1',0)
 server=asyncio.run_coroutine_threadsafe(listen(),loop).result();wsport=server.sockets[0].getsockname()[1]
 try:
  for adapter in ('napcat','olivos'):
   state=root/('state-'+adapter);webport=port();bridgeport=port();log=open('/tmp/pw-p5-package-'+adapter+'.log','w');process=None;thin=None;host_sends=[]
   cmd=[sys.executable,'-m','DeepSeekRP.personaweaver','--node',NODE,'--data-dir',str(state)]
   subprocess.run(cmd+['init'],cwd=package.parent,env=env,check=True,stdout=log,stderr=log)
   subprocess.run(cmd+['admin','admin','master'],cwd=package.parent,env=env,input='synthetic-password\n',text=True,check=True,stdout=log,stderr=log)
   # 启动端口是离线安装选择；所有产品运行参数随后由后台 HTTP 保存。
   config=json.loads((state/'config.json').read_text());config['web']['port']=webport;(state/'config.json').write_text(json.dumps(config))
   url=f'http://127.0.0.1:{webport}';cookie=http.cookiejar.CookieJar();opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie));csrf=''
   def api(path,body=None,method=None,headers=None):
    request=urllib.request.Request(url+path,data=None if body is None else json.dumps(body).encode(),method=method,headers={'Origin':url,'Content-Type':'application/json','X-CSRF-Token':csrf,**(headers or {})})
    with opener.open(request,timeout=15) as response:return json.load(response)
   def launch():return subprocess.Popen(cmd+['serve'],cwd=package.parent,env=env,stdout=log,stderr=log)
   try:
    process=launch();until(lambda:urllib.request.urlopen(url,timeout=1).status==200)
    csrf=api('/api/auth/login',{'username':'admin','password':'synthetic-password'})['csrf']
    cfg=api('/api/config');cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',id='synthetic',api_key_env='PW_MODEL_KEY')
    if adapter=='napcat':cfg['value']['napcat'].update(enabled=True,url=f'ws://127.0.0.1:{wsport}',bot_id='bot')
    else:cfg['value']['bridge'].update(enabled=True,port=bridgeport)
    api('/api/config',cfg['value'],'PUT',{'If-Match':cfg['revision']});assert api('/api/model-check',{})['status']=='verified'
    api('/api/control',dict(action='scope',bot_id='bot',scope_type='group',scope_id='g',adapter=adapter,enabled=True,silent=False));api('/api/control',dict(action='start'))
    segments=[{'type':'text','data':{'text':'packaged image E2E'}},{'type':'image','data':{'file':'base64://'+PNG}}]
    before=len(sends)
    if adapter=='napcat':
     until(lambda:api('/api/status')['napcat']['online'])
     asyncio.run_coroutine_threadsafe(clients[-1].send(json.dumps(dict(post_type='message',message_type='group',self_id='bot',user_id='person',group_id='g',message_id='m1',message=segments))),loop).result()
    else:
     thin=ThinBridge('bot',lambda *args:host_sends.append(args),f'ws://127.0.0.1:{bridgeport}','synthetic-bridge',root/'host-ledger.sqlite')
     until(lambda:'bot' in api('/api/status')['bridge']['bots']);thin.enqueue(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m1',text='packaged image E2E',segments=segments,mentions=[]))
    status=until(lambda:(s if (s:=api('/api/status'))['inputs'] and s['inputs'][0]['status']=='complete' else None))
    assert status['deliveries'][0]['status']==('confirmed' if adapter=='napcat' else 'unknown'),status
    assert len(sends)-before==1 if adapter=='napcat' else len(host_sends)==1
    q='?bot_id=bot&scope_type=group&scope_id=g';catalog=api('/api/history'+q);session=catalog['current'];calls=len(provider.calls)
    history=api('/api/history'+q+'&session='+session+'&limit=100');assert history['status']=='ready' and history['deliveries'];assert len(provider.calls)==calls
    events=json.dumps(history['events']);assert 'internal packaged result' in events and 'tool/call' in events
    image_event=next(e for e in history['events'] if '"attachment"' in json.dumps(e))
    image=api('/api/history'+q+'&session='+session+'&attachment_seq='+str(image_event['seq']));assert image['data']==PNG
    api('/api/control',{'action':'pause'});process.terminate();assert process.wait(30)==0;process=None
    saved=root/('backup-'+adapter);restored=root/('restored-'+adapter);snapshot(state,saved);restore(saved,restored);assert hashes(restored)==hashes(state)
    process=launch();until(lambda:urllib.request.urlopen(url,timeout=1).status==200)
    csrf=api('/api/auth/login',{'username':'admin','password':'synthetic-password'})['csrf'];history2=api('/api/history'+q+'&session='+session+'&limit=100');assert history2['events']==history['events'];assert len(provider.calls)==calls
    assert len(sends)-before==1 if adapter=='napcat' else len(host_sends)==1
    print(adapter,'PASS: unpacked CLI + authenticated config + HTTP Responses/SSE + WS ingress/send + image + history + pause/restart/no resend + whole-state snapshot/restore',flush=True)
   finally:
    if thin:thin.close()
    if process:process.terminate();process.wait(30)
    log.close()
 finally:
  provider.shutdown();provider.server_close()
  async def close_ws():server.close();await server.wait_closed()
  asyncio.run_coroutine_threadsafe(close_ws(),loop).result(10);loop.call_soon_threadsafe(loop.stop)
 print('NOT TESTED: real Provider key/model quality, logged-in NapCat/OlivOS, authorized QQ scope. All endpoints synthetic loopback; production artifact imports no Mock/test module.')
