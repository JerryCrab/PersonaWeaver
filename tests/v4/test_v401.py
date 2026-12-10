"""v4.0.1快速合同：合成数据，不创建dsh、不访问模型。"""
import copy,gzip,hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.context_payloads import memory,project
from DeepSeekRP.personaweaver.request_stats import request_stats,usage_summary
from DeepSeekRP.personaweaver import assets
from DeepSeekRP.personaweaver.storage import Conflict
class V401Pure(unittest.TestCase):
 def test_projection_fields_digest_and_write_cas(self):
  source=dict(summary='事实',period_start='开始',period_end='结束',participants_json='["人"]',entries_json='["补充"]',revision=5,bot_id='secret-internal',new_unknown='hidden',created_at='hidden',keywords_json='["索引"]')
  v=memory('event','e',source);self.assertEqual(v['period'],dict(start='开始',end='结束'));self.assertEqual(v['entries'],['补充']);self.assertNotIn('revision',v);self.assertNotIn('hidden',json.dumps(v));self.assertNotIn('secret-internal',json.dumps(v))
  d=dict(kind='event',id='e',content=source,digest='original');a=project(d);source['revision']=6;self.assertEqual(project(d)['digest'],a['digest']);source['summary']='更新';self.assertNotEqual(project(d)['digest'],a['digest'])
  value=dict(revision=8,profile_generation=99,entries=[dict(entry_id='x',category='事实',text='文本',basis='self',status='disputed',in_current=True,unknown='hidden')])
  self.assertNotIn('entry_id',memory('profile','p',value)['entries'][0]);write=memory('profile','p',value,writing=True);self.assertEqual(write['revision'],8);self.assertEqual(write['entries'][0]['entry_id'],'x');self.assertNotIn('profile_generation',write)
 def test_weighted_cache_missing_reasoning_and_prefix(self):
  rows=[dict(status='complete',output_json=json.dumps(dict(usage=u))) for u in [dict(inputTokens=20,cacheReadTokens=80,cacheWriteTokens=0,outputTokens=10,reasoningTokens=6),dict(inputTokens=900,cacheReadTokens=0,cacheWriteTokens=0,outputTokens=20),{}]]
  s=usage_summary(rows);self.assertEqual(s['input'],1000);self.assertEqual(s['cache_ratio'],.08);self.assertEqual(s['output'],30);self.assertEqual(s['missing'],1)
  a=dict(model='m',tools=[],input=[dict(role='user',content='a'*400),dict(role='user',content='b')]);b=copy.deepcopy(a);b['input'][1]['content']='c';stats=request_stats(b,a);self.assertEqual(stats['reused_messages'],1);self.assertGreater(stats['prefix_ratio'],.5);b['tools']=[{'name':'changed'}];self.assertIsNone(request_stats(b,a)['prefix_ratio'])
 def test_usage_exact_total_partial_invalid_and_weighted_denominators(self):
  def summary(*usages):
   return usage_summary([dict(status='complete',output_json=json.dumps(dict(usage=u))) for u in usages])
  exact=dict(inputTokens=20,cacheReadTokens=40,totalTokens=120,outputTokens=20)
  a=summary(exact);self.assertEqual(a['input'],100);self.assertEqual(a['cache_ratio'],.4);self.assertEqual(a['covered'],1)
  partial=dict(inputTokens=20,cacheReadTokens=40,outputTokens=20)
  a=summary(partial,{},dict(outputTokens=3));self.assertEqual(a['covered'],0);self.assertEqual(a['missing'],3);self.assertEqual(a['input'],0);self.assertEqual(a['input_known_partial'],60);self.assertIsNone(a['cache_ratio']);self.assertEqual(a['output'],23)
  a=summary(exact,dict(inputTokens=900,cacheReadTokens=0,cacheWriteTokens=0,outputTokens=20),partial)
  self.assertEqual(a['input'],1000);self.assertEqual(a['cache_ratio'],.04);self.assertEqual(a['cache_covered'],2);self.assertEqual(a['missing'],1)
  a=summary(dict(inputTokens=0,cacheReadTokens=0,cacheWriteTokens=0,outputTokens=0,reasoningTokens=0));self.assertEqual(a['covered'],1);self.assertEqual(a['input'],0);self.assertIsNone(a['cache_ratio'])
  for bad in [dict(exact,totalTokens=50),dict(exact,cacheWriteTokens=0),dict(exact,reasoningTokens=21),dict(exact,inputTokens=-1),dict(exact,outputTokens=float('nan')),dict(exact,cacheReadTokens=float('inf')),dict(exact,inputTokens=True),dict(exact,inputTokens=.5),dict(exact,inputTokens=10**400)]:
   with self.subTest(bad=bad):
    a=summary(bad);self.assertEqual(a['invalid'],1);self.assertEqual(a['covered'],0);self.assertEqual(a['cache_covered'],0)
  a=summary(dict(inputTokens=20,totalTokens=120,outputTokens=20,reasoningTokens=5))
  self.assertEqual(a['covered'],1);self.assertEqual(a['input'],100);self.assertEqual(a['output'],20);self.assertEqual(a['reasoning'],5);self.assertEqual(a['cache_covered'],0)
 def test_chat_preview_and_measurement_use_actual_ordered_blocks(self):
  blocks=[dict(type='input_text',text=json.dumps(dict(kind='group',data=dict(sender_name='发送者',message_id='m')))),dict(type='input_text',text=json.dumps(dict(kind='chat_text',data=dict(text='前文')))),dict(type='input_image',image_url='data:image/png;base64,'),dict(type='input_text',text=json.dumps(dict(kind='chat_text',data=dict(text='后文'))))]
  stats=request_stats(dict(input=[dict(role='user',content=blocks)]));preview=stats['previews'][0]
  self.assertEqual(preview['kind'],'group');self.assertEqual(preview['text'],'发送者：\n前文\n[图片]\n后文')
  self.assertEqual(stats['image_count'],1);self.assertEqual(stats['items'][0]['image_tokens'],1024)
  self.assertEqual(stats['total_tokens'],stats['items'][0]['tokens']+stats['overhead_tokens'])
 def test_image_is_not_base64_tokens(self):
  import base64
  raw=Path('agent_runtime/tests/synthetic.png').read_bytes();url='data:image/png;base64,'+base64.b64encode(raw).decode();v=request_stats({'input':[{'role':'user','content':[{'type':'input_image','image_url':url},{'type':'input_image','image_url':url}]}]});self.assertEqual(v['image_count'],2);self.assertEqual(v['image_bytes'],2*len(raw));self.assertEqual(v['items'][0]['image_tokens'],2048)
class V401Assets(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.app=Application(self.tmp.name);self.app.control.configure_scope('bot','group','synthetic','test',False)
 def tearDown(self):self.app.close();self.tmp.cleanup()
 def prepared(self,sections):
  package=assets.export(self.app,'bot',sections);body=dict(package=package,bot_id='bot',sections=sections,operation_id='import-test');body['preview']=assets.preview(self.app,body)['preview'];return body
 def test_roundtrip_freeze_cas_and_bad_package(self):
  old=self.app.personas.get('bot');body=self.prepared(['persona','prompts']);self.assertNotIn('password',json.dumps(body));self.assertNotIn('master_accounts',json.dumps(body));assets.apply(self.app,body);self.assertEqual(self.app.personas.get('bot')['value'],old['value']);self.assertEqual(self.app.personas.get('bot')['revision'],old['revision']+1);assets.apply(self.app,body);self.assertEqual(self.app.personas.get('bot')['revision'],old['revision']+1)
  stale=self.prepared(['persona']);self.app.personas.save('bot',old['value'],old['revision']+1)
  with self.assertRaises(Conflict):assets.apply(self.app,{**stale,'operation_id':'stale'})
  bad=self.prepared(['config']);bad['package']['sections']['config']['napcat']['bot_id']='overwrite'
  with self.assertRaises(ValueError):assets.preview(self.app,bad)
 def test_combined_crash_recovery_no_duplicate_versions(self):
  body=self.prepared(['config','persona','prompts']);body['confirm_reset']=True
  body['package']['sections']['config']['recall']['limit']=7;body['preview']=assets.preview(self.app,body)['preview']
  with patch.object(self.app.config,'update',side_effect=OSError('injected')):
   with self.assertRaises(OSError):assets.apply(self.app,body)
  revision=self.app.personas.get('bot')['revision'];self.app.close();self.app=Application(self.tmp.name)
  assets.apply(self.app,body);self.assertEqual(self.app.personas.get('bot')['revision'],revision);self.assertFalse(self.app.config.get()['enabled']);self.assertFalse(self.app.config.get()['napcat']['enabled'])
 def test_explicit_upgrade_preserves_memory_and_assets(self):
  from DeepSeekRP.personaweaver.upgrade_v401 import upgrade
  self.app.memory.apply(('bot','group','synthetic'),'event','e',0,dict(summary='合成保留',period_start='2026-01-01',period_end='2026-01-02'),'seed')
  with tempfile.TemporaryDirectory() as destination:
   with self.assertRaises(ValueError):upgrade(self.tmp.name,Path(destination)/'backup')
   self.app.close();root=Path(self.tmp.name);before=(root/'memory.sqlite').read_bytes();self.assertEqual(upgrade(root)['mode'],'preview');self.assertEqual(before,(root/'memory.sqlite').read_bytes());result=upgrade(root,Path(destination)/'backup');self.assertEqual(result['mode'],'complete');self.app=Application(root)
   self.assertEqual(self.app.memory.read(('bot','group','synthetic'),'event','e')['summary'],'合成保留');self.assertFalse(self.app.control.status()['scopes'][0]['enabled']);self.assertTrue(self.app.control.status()['scopes'][0]['silent'])
 def test_reset_required_without_legacy_contract_and_precise_retention(self):
  from DeepSeekRP.personaweaver.upgrade_v401 import upgrade
  self.app.control.configure_scope('bot','private','second','test',False)
  old={r['scope']:r['session_id'] for r in self.app.control.status()['scopes']}
  for session in old.values():self.app.personas.freeze(session,'bot')
  persona=self.app.personas.get('bot');prompts=self.app.prompts.get()['items']
  config=self.app.config.get()
  with self.app.db.transaction() as c:c.execute('UPDATE context_contracts SET version=2')
  with self.assertRaisesRegex(ValueError,'v401_offline_upgrade_required'):self.app._ensure_dsh()
  with self.app.db.transaction() as c:
   c.execute('DELETE FROM context_contracts')
  self.app.close();self.app=Application(self.tmp.name)
  with self.app.db.transaction(read_only=True) as c:
   self.assertEqual(c.execute('SELECT count(*) FROM context_contracts').fetchone()[0],0)
  with self.assertRaisesRegex(ValueError,'v401_offline_upgrade_required'):self.app._ensure_dsh()
  root=Path(self.tmp.name)
  for folder in ('dsh','requests'):
   (root/folder).mkdir(exist_ok=True);(root/folder/'synthetic-old').write_text('synthetic')
  (root/'retained-file').write_text('preserve')
  self.app.close()
  with tempfile.TemporaryDirectory() as destination:
   backup=Path(destination)/'backup';upgrade(root,backup)
   self.assertTrue((backup/'dsh'/'synthetic-old').exists())
   self.assertFalse((root/'dsh').exists());self.assertFalse((root/'requests').exists())
   self.assertEqual((root/'retained-file').read_text(),'preserve')
   self.app=Application(root)
   self.assertEqual(self.app.personas.get('bot'),persona);self.assertEqual(self.app.prompts.get()['items'],prompts)
   self.assertEqual(self.app.config.get(),config)
   for row in self.app.control.status()['scopes']:
    self.assertNotEqual(row['session_id'],old[row['scope']]);self.assertFalse(row['enabled']);self.assertTrue(row['silent'])
   with self.app.db.transaction(read_only=True) as c:
    self.assertEqual(c.execute('SELECT count(*) FROM epoch_personas').fetchone()[0],2)
    self.assertEqual(c.execute('SELECT count(*) FROM context_contracts WHERE version=5').fetchone()[0],2)
 def test_head_preview_cas_and_frozen_prompt(self):
  from DeepSeekRP.personaweaver.context_head import preview
  from DeepSeekRP.personaweaver.admin_memory import maintain
  q=dict(bot_id='bot',scope_type='group',scope_id='synthetic');row=self.app.control.status()['scopes'][0];old=self.app.personas.freeze(row['session_id'],'bot');p=preview(self.app,q)
  self.app.prompts.save('context_extract_notice','合成新提取角色模板',1)
  self.assertEqual(self.app.personas.freeze(row['session_id'],'bot'),old)
  # 提取角色模板同属冻结首部；预览token也必须覆盖它，避免确认时漂移。
  self.app.prompts.save('context_protocol','合成新版协议',1)
  with self.assertRaises(Conflict):maintain(self.app,dict(action='clear_context',**q,expected_generation=p['generation'],head_preview=p['preview']))
  p=preview(self.app,q);maintain(self.app,dict(action='clear_context',**q,expected_generation=p['generation'],head_preview=p['preview']))
  current=self.app.control.status()['scopes'][0];new=self.app.personas.freeze(current['session_id'],'bot');self.assertIn('合成新版协议',new['rendered']);self.assertEqual(new['extraction_notice'],'合成新提取角色模板')
 def test_request_states_and_increment_idempotency(self):
  from DeepSeekRP.personaweaver.request_evidence import record,verify
  session=self.app.control.status()['scopes'][0]['session_id'];raw=json.dumps(dict(model='synthetic',input=[])).encode();digest=hashlib.sha256(raw).hexdigest();path=self.app.root/'requests'/digest[:2]/(digest+'.json.gz');path.parent.mkdir(parents=True);path.write_bytes(gzip.compress(raw))
  record(self.app,session,dict(phase='prepared',hash=digest,bytes=len(raw),attempt=1), 'call');record(self.app,session,dict(phase='sending'),'call')
  chunk=dict(phase='end',streaming=True,output_append='合成文字😀',output_offset=0);record(self.app,session,chunk,'call');record(self.app,session,chunk,'call')
  record(self.app,session,dict(phase='end',completed=True,usage=dict(inputTokens=10,outputTokens=2)),'call');record(self.app,session,dict(phase='sending'),'call')
  with self.app.db.transaction(read_only=True) as c:
   row=c.execute('SELECT * FROM model_requests').fetchone();self.assertEqual(row['status'],'complete');self.assertEqual(json.loads(row['output_json'])['output'],'合成文字😀')
  self.assertEqual(verify(self.app.root)['valid'],1)
  record(self.app,session,dict(phase='prepared',hash=digest,bytes=len(raw),attempt=1),'interrupted');record(self.app,session,dict(phase='sending'),'interrupted');self.app.close();self.app=Application(self.tmp.name)
  with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute("SELECT status FROM model_requests WHERE id='interrupted'").fetchone()[0],'uncertain')
  path.write_bytes(b'corrupt');self.assertEqual(verify(self.app.root)['invalid'],1)
 def test_explicit_other_bot_mapping_and_frozen_task(self):
  package=assets.export(self.app,'bot',['persona','prompts']);package['sections']['persona']['value']['姓名']='映射人格';package['sections']['persona'].pop('structure')  # explicit legacy text-only import
  self.app.control.configure_scope('other','private','synthetic','test',False);cfg=self.app.config.snapshot();cfg['value']['napcat']['bot_id']='other';self.app.config.update(cfg['value'],cfg['revision'])
  frozen=self.app.prompts.freeze('job:synthetic');body=dict(package=package,bot_id='other',sections=['persona','prompts'],operation_id='mapped');body['preview']=assets.preview(self.app,body)['preview'];assets.apply(self.app,body)
  self.assertEqual(self.app.personas.get('other')['value']['姓名'],'映射人格');self.assertNotEqual(self.app.personas.get('bot')['value']['姓名'],'映射人格');self.assertEqual(self.app.prompts.freeze('job:synthetic'),frozen)
