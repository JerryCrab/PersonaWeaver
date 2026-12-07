"""只读请求统计：字符兼容估算，不把base64当文本；usage与估算分栏。"""
import base64
import hashlib
import json
import math
import struct
from collections import OrderedDict
_IMAGE_CACHE=OrderedDict()
_TEXT_CACHE=OrderedDict()

def text_tokens(text):
    # 无额外模型请求；保守CJK逐字/其他字符约4字一个token。明确不是计费分词器。
    key=hashlib.sha256(text.encode()).hexdigest()
    if key in _TEXT_CACHE:return _TEXT_CACHE[key]
    result=sum(1 for c in text if ord(c)>127)+math.ceil(sum(1 for c in text if ord(c)<=127)/4)
    _TEXT_CACHE[key]=result
    if len(_TEXT_CACHE)>1024:_TEXT_CACHE.popitem(last=False)
    return result

def image_info(url):
    key=hashlib.sha256(url.encode()).hexdigest()
    if key in _IMAGE_CACHE:return _IMAGE_CACHE[key]
    raw=base64.b64decode(url.split(',',1)[1]) if url.startswith('data:') and ',' in url else b''
    width=height=None
    if raw.startswith(b'\x89PNG') and len(raw)>=24:width,height=struct.unpack('>II',raw[16:24])
    elif raw[:2]==b'\xff\xd8':
        pos=2
        while pos+4<len(raw):
            if raw[pos]!=255:break
            tag=raw[pos+1];size=int.from_bytes(raw[pos+2:pos+4],'big')
            if tag in (0xc0,0xc1,0xc2) and pos+9<=len(raw):height,width=struct.unpack('>HH',raw[pos+5:pos+9]);break
            if size<2:break
            pos+=2+size
    result=dict(bytes=len(raw),width=width,height=height,tokens=1024,method='保守视觉上界1024/图；非实测计费')
    _IMAGE_CACHE[key]=result
    if len(_IMAGE_CACHE)>512:_IMAGE_CACHE.popitem(last=False)
    return result

def measure(value):
    images=[]
    def strip(v):
        if isinstance(v,dict):
            if v.get('type') in ('input_image','image_url'):
                url=v.get('image_url','');url=url.get('url','') if isinstance(url,dict) else url
                images.append(image_info(url));return {'type':v['type']}
            return {k:strip(x) for k,x in v.items()}
        if isinstance(v,list):return [strip(x) for x in v]
        return v
    text=text_tokens(json.dumps(strip(value),ensure_ascii=False,separators=(',',':')))
    return dict(text_tokens=text,image_tokens=sum(i['tokens'] for i in images),tokens=text+sum(i['tokens'] for i in images),images=images)

def request_stats(body,previous=None):
    messages=body.get('input',body.get('messages',[]))
    if isinstance(messages,str):messages=[{'role':'user','content':messages}]
    items=[measure(m) for m in messages]
    overhead=measure({k:v for k,v in body.items() if k not in ('input','messages')})['tokens']
    total=overhead+sum(x['tokens'] for x in items)
    same=0;prefix=0;baseline=False
    if previous:
        old=previous.get('input',previous.get('messages',[]))
        a={k:v for k,v in body.items() if k not in ('input','messages')};b={k:v for k,v in previous.items() if k not in ('input','messages')}
        baseline=a==b and isinstance(old,list)
        if baseline:
            prefix=overhead
            for x,y,m in zip(messages,old,items):
                if x!=y:break
                same+=1;prefix+=m['tokens']
    previews=[]
    for index,m in enumerate(messages):
        if index<same:continue
        texts=[];kind=m.get('role',m.get('type','输入')) if isinstance(m,dict) else '输入'
        content=m.get('content',m.get('arguments',m.get('output',''))) if isinstance(m,dict) else m
        for part in content if isinstance(content,list) else [content]:
            if isinstance(part,dict) and part.get('type') in ('input_image','image_url'):
                texts.append('[图片]');continue
            text=part.get('text','') if isinstance(part,dict) else str(part)
            if text:
                try:
                    parsed=json.loads(text);part_kind=parsed.get('kind',kind);kind=kind if kind=='group' and part_kind.startswith('chat_') else part_kind;data=parsed.get('data',parsed)
                    if isinstance(data,dict):
                        if part_kind=='group':text=str(data.get('sender_name') or data.get('sender_id') or '发送者')+'：'
                        elif part_kind=='chat_text':text=data.get('text','')
                        elif part_kind=='chat_mention':text='@'+str(data.get('id',''))
                        elif part_kind=='chat_reply':text='引用消息 '+str(data.get('message_id',''))
                        elif part_kind=='chat_segment':text='['+str(data.get('type','未知片段'))+']'+str(data.get('text',''))
                        elif kind=='memory':text=str(data.get('memory_type','记忆'))+'：'+str(data.get('summary') or data.get('legacy_description') or '；'.join(e.get('text','') for e in data.get('entries',[]) if isinstance(e,dict)))
                        elif kind=='conversation_summary':text=str(data.get('text',''))
                        elif kind in ('control','continuation','extraction_task','job_result'):text=str(data.get('instruction') or data.get('status') or '程序控制通知')
                except (ValueError,AttributeError):pass
                texts.append(text[:240])
        previews.append(dict(index=index,kind=kind,text='\n'.join(texts)[:400],tokens=items[index]['tokens']))
    return dict(previews=previews[:8],changed_messages=len(previews),method='local-char-v1（CJK逐字/其他约4字符；图片1024保守上界）',items=items,overhead_tokens=overhead,total_tokens=total,image_count=sum(len(x['images']) for x in items),image_bytes=sum(i['bytes'] for x in items for i in x['images']),prefix_tokens=prefix if baseline else None,prefix_ratio=prefix/total if baseline and total else None,reused_messages=same,baseline=baseline)

def normalized_usage(usage):
    """与锁定dsh normalizeUsage同口径；另返回部分已知量，绝不当完整分母。"""
    names=('inputTokens','outputTokens','cacheReadTokens','cacheWriteTokens','reasoningTokens','totalTokens')
    def count(v):return not isinstance(v,bool) and isinstance(v,(int,float)) and 0<=v<=2**53-1 and math.isfinite(v) and v==int(v)
    if not isinstance(usage,dict) or any(k in usage and not count(usage[k]) for k in names):return dict(invalid=True)
    i,o,r,w,reason,total=(usage.get(k) for k in names)
    known=sum(x for x in (i,r,w) if x is not None)
    if known>2**53-1 or reason is not None and o is not None and reason>o:return dict(invalid=True)
    exact=None
    if total is not None and o is not None:
        exact=total-o
        if exact<known or exact<0 or all(x is not None for x in (i,r,w)) and exact!=known:return dict(invalid=True)
    elif total is None and all(x is not None for x in (i,o,r,w)):
        if known+o>2**53-1:return dict(invalid=True)
        exact=known
    # 上游要求input/output都可得；缺一项只公开已知部分，不计覆盖。
    complete=exact is not None and i is not None and o is not None
    return dict(invalid=False,complete=complete,input=exact if complete else None,known=known,output=o,reasoning=reason,read=r)

def usage_summary(rows):
    result=dict(calls=len(rows),covered=0,input=0,input_known_partial=0,partial=0,invalid=0,output=0,output_covered=0,reasoning=0,reasoning_covered=0,cache_read=0,cache_covered=0,cache_input_denominator=0,unknown=0)
    for row in rows:
        usage=json.loads(row['output_json']).get('usage') or {}
        if row['status']=='uncertain':result['unknown']+=1
        v=normalized_usage(usage)
        if v['invalid']:result['invalid']+=1;continue
        if v['complete']:
            result['covered']+=1;result['input']+=v['input']
            if v['read'] is not None:
                result['cache_covered']+=1;result['cache_read']+=v['read'];result['cache_input_denominator']+=v['input']
        else:
            result['input_known_partial']+=v['known']
            if usage:result['partial']+=1
        if v['output'] is not None:result['output']+=v['output'];result['output_covered']+=1
        if v['reasoning'] is not None and v['output'] is not None:result['reasoning']+=v['reasoning'];result['reasoning_covered']+=1
    result['cache_ratio']=result['cache_read']/result['cache_input_denominator'] if result['cache_input_denominator'] else None
    result['missing']=len(rows)-result['covered'];result['scope']='所选session实际attempt；input仅完整统计，缺口已知分量另列；output仅已返回有效部分；reasoning为output子项；不混加提取分支'
    return result
