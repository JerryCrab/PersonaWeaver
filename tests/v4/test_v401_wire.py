"""受影响真实dsh专项：只访问合成本机SSE，不调用平台。"""
import base64,gzip,hashlib,io,json,tempfile,threading,unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from DeepSeekRP.tests.v4.test_runtime import Provider,NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.request_evidence import view,body
class CapturingProvider(Provider):
 def do_POST(self):
  raw=self.rfile.read(int(self.headers['Content-Length']));self.server.raw.append(raw);self.rfile=io.BytesIO(raw);super().do_POST()
class V401Wire(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.env=patch.dict('os.environ',{'PW_TEST_KEY':'synthetic-not-body'});self.env.start();self.provider=ThreadingHTTPServer(('127.0.0.1',0),CapturingProvider);self.provider.calls=[];self.provider.raw=[];self.provider.only_internal=True;threading.Thread(target=self.provider.serve_forever,daemon=True).start()
  self.app=Application(self.tmp.name,NODE);cfg=self.app.config.snapshot();cfg['value']['model'].update(base_url=f'http://127.0.0.1:{self.provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');self.app.config.update(cfg['value'],cfg['revision']);self.row=self.app.control.configure_scope('bot','group','g','test',True)
 def tearDown(self):self.app.close();self.provider.shutdown();self.provider.server_close();self.env.stop();self.tmp.cleanup()
 def message(self,ident,text,segments=[]):
  self.app.control.accept(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id=ident,text=text,segments=segments),'test');self.app._drain(self.row['scope'])
 def test_exact_final_wire_projection_and_read_only_observation(self):
  self.app.memory.apply(('bot','group','g'),'event','e',0,dict(summary='合成记忆苹果',period_start='2026-01-01',period_end='2026-01-02'),'seed')
  image=Path('agent_runtime/tests/synthetic.png').read_bytes();self.message('m1','苹果',[dict(type='image',inline=base64.b64encode(image).decode(),mime='image/png')]);self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
  self.message('m2','苹果再次');self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
  q=dict(bot_id='bot',scope_type='group',scope_id='g',session=self.row['session_id']);data=view(self.app,q);self.assertTrue(view(self.app,{**q,'since':data['version']})['unchanged']);first_page=view(self.app,{**q,'limit':'1'});second_page=view(self.app,{**q,'limit':'1','before':str(first_page['next'])});self.assertNotEqual(first_page['items'][0]['id'],second_page['items'][0]['id']);self.assertEqual(len(data['items']),len(self.provider.raw));self.assertGreaterEqual(len(data['items']),2)
  snapshots=[body(self.app,r['body_hash']).encode() for r in reversed(data['items'])];self.assertEqual(snapshots,self.provider.raw)
  for raw in snapshots:self.assertNotIn(b'synthetic-not-body',raw)
  first=json.loads(snapshots[0]);images=[b for m in first['input'] for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='input_image'];self.assertEqual(base64.b64decode(images[0]['image_url'].split(',',1)[1]),image);system=first['input'][0]['content'];self.assertLess(system.index('第一部分：元任务与消息协议'),system.index('第二部分：核心人格'));self.assertLess(system.index('第二部分：核心人格'),system.index('第三部分：服务端绑定环境'))
  text=json.dumps(first,ensure_ascii=False);self.assertIn('memory_type',text);self.assertNotIn('extractor_model',text);self.assertNotIn('record_digest',text)
  calls=len(self.provider.calls);files={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.app.root/'dsh').rglob('*') if p.is_file()};opened=set(self.app.opened)
  for _ in range(3):view(self.app,q)
  self.assertEqual(len(self.provider.calls),calls);self.assertEqual(opened,self.app.opened);self.assertEqual(files,{p:hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
  with self.assertRaises(PermissionError):view(self.app,{**q,'session':'outside'})
 def test_long_unicode_output_exact_persistence(self):
  original='a'*15999+'😀'+'b'*15999+'🧑‍💻结束';self.provider.response_text=original
  self.message('unicode','合成长输出')
  self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
  q=dict(bot_id='bot',scope_type='group',scope_id='g',session=self.row['session_id'])
  item=view(self.app,q)['items'][0];self.assertEqual(item['status'],'complete')
  detail=view(self.app,{**q,'request':item['id'],'output_only':'1'})
  self.assertEqual(detail['output']['output'],original);self.assertNotIn('raw',detail);self.assertEqual(len(self.provider.raw),1)
 def test_snapshot_failure_prevents_http(self):
  (self.app.root/'requests').write_text('injected not a directory');self.message('m1','合成失败');self.assertEqual(self.provider.raw,[]);self.assertNotEqual(self.app.control.status()['inputs'][0]['status'],'complete')
