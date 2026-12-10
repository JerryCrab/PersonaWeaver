"""T21实际入站规范化→本机HTTP→持久请求快照；无真实平台连接。"""
import base64,hashlib,json,re,unittest
from pathlib import Path
from types import SimpleNamespace
from DeepSeekRP.tests.v4 import test_v401_wire as fixtures
from DeepSeekRP.adapters.napcat.client import normalize
from DeepSeekRP.adapters.olivos.thin import OlivOSAdapter
from DeepSeekRP.personaweaver.request_evidence import view,body

class ChatWire(unittest.TestCase):
 setUp=fixtures.V401Wire.setUp
 tearDown=fixtures.V401Wire.tearDown
 def test_platform_normalization_order_ownership_and_persisted_requests(self):
  raw=Path('agent_runtime/tests/synthetic.png').read_bytes();encoded=base64.b64encode(raw).decode()
  second_raw=Path('agent_runtime/tests/visual-detail.png').read_bytes();self.assertNotEqual(raw,second_raw)
  cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
  def nap(ident,parts):
   return normalize(dict(post_type='message',message_type='group',self_id='bot',user_id='person',group_id='g',message_id=ident,time=123,sender={'nickname':'昵称'},message=parts))
  def oliv(ident,text):
   captured=[];adapter=OlivOSAdapter();adapter.clients['bot']=SimpleNamespace(enqueue=lambda m:captured.append(m) or True,socket=None,policy=[])
   event=SimpleNamespace(bot_info=SimpleNamespace(id='bot'),data=SimpleNamespace(user_id='person',group_id='g',message_id=ident,sender={'name':'昵称'},message=text))
   self.assertTrue(adapter.handle(event,True,None,None));return captured[0]
  image={'type':'image','data':{'file':'base64://'+encoded}}
  second_image={'type':'image','data':{'file':'base64://'+base64.b64encode(second_raw).decode()}}
  cases=[
   (nap('nap-text',[{'type':'text','data':{'text':'UNIQUE_BODY'}}]),['UNIQUE_BODY'],['chat_text']),
   (oliv('oliv-mixed','OLIV_BEFORE[CQ:image,file=base64://'+encoded+']OLIV_AFTER[CQ:at,qq=bot][CQ:reply,id=nap-text]'),['OLIV_BEFORE','OLIV_AFTER'],['chat_text','image','chat_text','chat_mention','chat_reply']),
   (nap('intentional-repeat',[{'type':'text','data':{'text':'REPEAT'}},image,{'type':'text','data':{'text':'REPEAT'}}]),['REPEAT','REPEAT'],['chat_text','image','chat_text']),
   (nap('pure-image',[image]),[],['image']),
   (nap('many-images',[image,second_image]),[],['image','image']),
  ]
  base=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person')
  cases += [
   (dict(base,message_id='flat',text='FLAT_BODY',segments=[{'type':'text','text':'FLAT_BODY'}]),['FLAT_BODY'],['chat_text']),
   (dict(base,message_id='fallback',text='FALLBACK_BODY',segments=[]),['FALLBACK_BODY'],['chat_text']),
   (dict(base,message_id='image-caption',text='CAPTION_BODY',segments=[image]),['CAPTION_BODY'],['image','chat_text']),
   (nap('natural-identities',[{'type':'text','data':{'text':'bot_id scope_type scope_id bot g'}},{'type':'at','data':{'qq':'bot'}}]),['bot_id scope_type scope_id bot g'],['chat_text','chat_mention'])
  ]
  first_chat=None;seen_image_ids=set()
  for data,texts,kinds in cases:
   with self.subTest(message=data['message_id']):
    self.app.accept(data,'test');self.app._drain(self.row['scope'])
    self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
    request=json.loads(self.provider.raw[-1]);chats=[]
    for m in request['input']:
     if m.get('role')!='user':continue
     content=m.get('content',[])
     if content and content[0].get('type')=='input_text':
      try:header=json.loads(content[0]['text'])
      except ValueError:continue
      if header.get('kind')=='group':chats.append((header,m))
    header,current=next((h,m) for h,m in chats if h['data']['message_id']==data['message_id'])
    self.assertEqual(sum(h['data']['message_id']==data['message_id'] for h,m in chats),1)
    self.assertTrue(set(header['data'])<=set(['sender_id','sender_name','message_id','timestamp','mentions','reply_to','reply_snapshot','text_placement']))
    self.assertEqual(header['control'],dict(reply_policy='require' if data.get('mentions') else 'auto'))
    parts=[];labels=0;image_ids=[]
    for index,p in enumerate(current['content'][1:],1):
     if p['type']=='input_image':parts.append(('image',p));continue
     try:parsed=json.loads(p['text'])
     except ValueError:
      if re.fullmatch(r'\[image:img_[a-f0-9]{32}\]',p['text']):
       self.assertNotIn(p['text'],seen_image_ids);seen_image_ids.add(p['text']);image_ids.append(p['text'])
       self.assertTrue(current['content'][index+1]['text'].startswith('Image "input-image" (sha256:'))
       self.assertEqual(current['content'][index+2]['type'],'input_image');continue
      self.assertTrue(p['text'].startswith('Image "input-image" (sha256:'))
      self.assertRegex(current['content'][index-1]['text'],r'^\[image:img_[a-f0-9]{32}\]$')
      image=current['content'][index+1];self.assertEqual(image['type'],'input_image')
      self.assertIn(hashlib.sha256(base64.b64decode(image['image_url'].split(',',1)[1])).hexdigest(),p['text'])
      labels+=1;continue
     parts.append((parsed['kind'],parsed))
    self.assertEqual(len(image_ids),kinds.count('image'))
    self.assertEqual(labels,kinds.count('image')) # 锁定dsh附带的原图标签，不是聊天正文副本
    self.assertEqual([k for k,p in parts],kinds)
    self.assertEqual([p['data']['text'] for k,p in parts if k=='chat_text'],texts)
    actual_images=[base64.b64decode(p['image_url'].split(',',1)[1]) for k,p in parts if k=='image']
    self.assertEqual(actual_images,[raw,second_raw] if data['message_id']=='many-images' else [raw]*kinds.count('image'))
    if data['message_id']=='image-caption':self.assertEqual(header['data']['text_placement'],'aggregate_fallback_after_segments_order_unknown')
    if data['message_id']=='oliv-mixed':
     self.assertEqual(header['data']['reply_snapshot']['plain_text'],'UNIQUE_BODY')
     self.assertEqual(next(p['data']['id'] for k,p in parts if k=='chat_mention'),'bot')
     self.assertEqual(next(p['data']['message_id'] for k,p in parts if k=='chat_reply'),'nap-text')
    if first_chat is None:first_chat=current;self.assertEqual(json.dumps(current).count('UNIQUE_BODY'),1)
    else:self.assertEqual(next(m for h,m in chats if h['data']['message_id']=='nap-text'),first_chat) # 正常前缀复用不是单消息重复
    system=request['input'][0]['content']
    self.assertIn('bot_id',system);self.assertIn('scope_id',system);self.assertIn('scope_type',system)
    q=dict(bot_id='bot',scope_type='group',scope_id='g',session=self.row['session_id'])
    latest=view(self.app,q)['items'][0]
    self.assertEqual(body(self.app,latest['body_hash']).encode(),self.provider.raw[-1])
    from DeepSeekRP.personaweaver.request_stats import request_stats
    preview=request_stats(dict(input=[current]))['previews'][0]
    self.assertEqual(preview['kind'],'group')
    for text in set(texts):self.assertIn(text,preview['text'])
    if 'image' in kinds:self.assertIn('[图片]',preview['text'])
  with self.app.db.transaction(read_only=True) as c:
   saved=json.loads(c.execute("SELECT payload FROM inputs WHERE message_id='nap-text'").fetchone()[0])
   self.assertEqual(saved['bot_id'],'bot');self.assertEqual(saved['scope_id'],'g');self.assertEqual(saved['text'],'UNIQUE_BODY')
  native=self.app.dsh.request('session_history',session=self.row['session_id'],limit=100)
  all_events=list(native['events'])
  while native['next'] is not None:
   native=self.app.dsh.request('session_history',session=self.row['session_id'],limit=100,offset=native['next'],boundary=native['boundary']);all_events.extend(native['events'])
  admitted=[e for e in all_events if e['type']=='user/message' and e['data'].get('source',{}).get('kind')=='pw-chat']
  self.assertEqual(len(admitted),len(cases));self.assertTrue(all(e['data']['source']['input_seq']>0 for e in admitted))
