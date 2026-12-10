"""v4.0.1领域白名单；内部装载描述与模型正文严格分开。"""
import json
from .storage import fingerprint
from .time_display import local_time
VERSION=2

def decoded(value, fallback):
    if isinstance(value,str):
        try:return json.loads(value)
        except ValueError:return fallback
    return value if value is not None else fallback

def pick(value, names):
    return {k:value[k] for k in names if k in value and value[k] not in (None,'',[],{})}

def memory(kind, ident, value, *, writing=False):
    result={'memory_type':kind,'ref':{'kind':kind,'id':ident}}
    if kind=='event':
        result.update(pick(value,('summary',)))
        period=pick(value,('period_start','period_end'))
        if period:result['period']={k.removeprefix('period_'):local_time(v) for k,v in period.items()}
        participants=decoded(value.get('participants_json',value.get('participants')),[])
        result['participants']=[pick(p,('id','name','person_id')) if isinstance(p,dict) else p for p in participants]
        result['entries']=decoded(value.get('entries_json',value.get('entries')),[])
        if writing:result.update(pick(value,('memory_status','extraction_status')))
    elif kind=='profile':
        result.update(pick(value,('display_name','legacy_description')))
        result['entries']=[pick(e,('entry_id','category','text','basis','status','in_current') if writing else ('category','text','basis','status')) for e in value.get('entries',[]) if writing or e.get('in_current',True) and e.get('status','active') in ('active','disputed')]
    elif kind=='knowledge':
        entries=value.get('entries',[value] if 'text' in value else [])
        result['entries']=[pick(e,('entry_id','category','text','basis','status') if writing else ('category','text','basis','status')) for e in entries if writing or e.get('status','active') in ('active','disputed')]
    else:raise ValueError('invalid_memory_kind')
    if writing:
        result.update(pick(value,('revision','partial','write_id','instruction')))
        result['revision']=value.get('revision',0)
        # 写schema形状，revision/entry_id用于CAS；scope与内部删除代次仍由服务端绑定。
        if kind=='event':
            result.update({k:local_time(value[k]) for k in ('period_start','period_end') if k in value})
            result['keywords']=decoded(value.get('keywords_json',value.get('keywords')),[])
        if kind=='knowledge':
            for entry,original in zip(result['entries'],entries):entry['keywords']=decoded(original.get('keywords_json',original.get('keywords')),[])
    return {k:v for k,v in result.items() if v not in (None,'',[],{})}

def project(doc):
    result=dict(doc)
    result['visible']=memory(doc['kind'],doc['id'],doc['content'])
    result['projection_version']=VERSION
    result['record_digest']=doc['digest']
    result['digest']=fingerprint([VERSION,result['visible']])
    return result

def tool_result(c,session,method,args,result,writing=False):
    if method=='read_memory':
        if 'query' in args:return result
        if args.get('id'):return memory(args['kind'],args['id'],result,writing=writing)
        return {'memories':[pick(r,('id','revision','summary','status') if writing else ('id','summary','status')) for r in result['memories']],**pick(result,('next_offset','write_id'))}
    if method.startswith('apply_'):
        value=pick(result,('status','kind','id','revision','changed'))
        if 'merged' in result:value['merged']=[pick(r,('status','id','revision')) for r in result['merged']]
        return value
    return result
