"""同一 JSON 合同驱动提示和结构验证；跨行 CAS/历史保留由仓储执行。"""
import copy
import json
from datetime import datetime
from pathlib import Path
from .migrate import clean

CONTRACT=json.loads(Path(__file__).with_suffix('.json').read_text())


def check(schema,value,path='value'):
    """Validate the small explicit JSON-schema vocabulary used by this product (no coercion)."""
    typ=schema.get('type')
    valid={'object':lambda:isinstance(value,dict),'array':lambda:isinstance(value,list),'string':lambda:isinstance(value,str),
           'integer':lambda:type(value) is int,'boolean':lambda:type(value) is bool}
    if typ and not valid[typ]():raise ValueError('schema_type:'+path)
    if 'enum' in schema and value not in schema['enum']:raise ValueError('schema_enum:'+path)
    if typ=='object':
        props=schema.get('properties',{})
        if any(k not in value for k in schema.get('required',[])):raise ValueError('schema_required:'+path)
        if schema.get('additionalProperties') is False and set(value)-set(props):raise ValueError('schema_fields:'+path)
        for k,v in value.items():
            if k in props:check(props[k],v,path+'.'+k)
    if typ=='array':
        if not schema.get('minItems',0)<=len(value)<=schema.get('maxItems',len(value)):raise ValueError('schema_items:'+path)
        for i,v in enumerate(value):check(schema['items'],v,path+'.'+str(i))
    if typ=='string':
        if not schema.get('minLength',0)<=len(value)<=schema.get('maxLength',len(value)):raise ValueError('schema_length:'+path)
        if schema.get('minLength',0)>0 and not value.strip():raise ValueError('schema_empty:'+path)
    if typ=='integer' and not schema.get('minimum',value)<=value<=schema.get('maximum',value):raise ValueError('schema_range:'+path)


def value_schema(kind,action='apply'):
    if kind not in CONTRACT['values']:raise ValueError('invalid_kind')
    if action=='delete':return {'type':'object','properties':{'action':{'type':'string','enum':['delete']}},'required':['action'],'additionalProperties':False}
    schema=copy.deepcopy(CONTRACT['values'][kind])
    if action=='merge' and kind=='event':
        schema['properties']['action']['enum']=['merge'];schema['properties']['action'].pop('default',None)
        schema['properties']['sources']={'type':'array','minItems':1,'maxItems':20,'items':{'type':'object','properties':{'kind':{'type':'string','enum':['event']},'id':{'type':'string','minLength':1,'maxLength':200},'expected_revision':{'type':'integer','minimum':1}},'required':['kind','id','expected_revision'],'additionalProperties':False}}
        schema['required']+=['action','sources']
    elif action!='apply':raise ValueError('invalid_memory_action')
    return schema


def validate_value(kind,value,actions=False):
    if not isinstance(value,dict):raise ValueError('invalid_memory_value')
    if not actions and ('action' in value or 'sources' in value):raise ValueError('repository_content_only')
    action=value.get('action','apply')
    check(value_schema(kind,action),value)
    if clean(value)!=value:raise ValueError('evidence_fields_not_supported')
    if action=='delete':return
    if kind=='event':
        try:
            if datetime.fromisoformat(value['period_end'])<datetime.fromisoformat(value['period_start']):raise ValueError()
        except (ValueError,TypeError):raise ValueError('invalid_event_period') from None
    else:
        rules=CONTRACT['rules']
        ids=[x['entry_id'] for x in value['entries'] if 'entry_id' in x]
        if len(ids)!=len(set(ids)):raise ValueError('duplicate_entry')
        for item in value['entries']:
            if kind=='profile' and item['category'] in ('alias','preferred_address') and len(item['text'])>rules['profile_name_max_length']:raise ValueError('name_length')
            if kind=='knowledge' and item['basis']!=rules['knowledge_basis'][item['category']]:raise ValueError('entry_basis')
        active=[x for x in value['entries'] if x.get('status','active') in ('active','disputed') and x.get('in_current',True)]
        if kind=='profile' and (len(active)>rules['profile_current_capacity'] or sum(x['category']=='preferred_address' and x.get('status','active')=='active' for x in active)>rules['profile_active_preferred_address']):raise ValueError('profile_capacity')


def validate_operation(args):
    check(CONTRACT['envelope'],args,'operation')
    if args['kind']=='knowledge' and args['id']!='scope':raise ValueError('knowledge_id_must_be_scope')
    validate_value(args['kind'],args['value'],actions=True)


WRITE_TOOLS={f'apply_{kind}_memory':kind for kind in ('event','profile','knowledge')}


def write_schema(kind):
    """Model-facing v2 contract; repository maintenance shapes remain private."""
    value=copy.deepcopy(CONTRACT['values'][kind]);value['properties'].pop('action',None)
    ident=copy.deepcopy(CONTRACT['envelope']['properties']['id'])
    revision=copy.deepcopy(CONTRACT['envelope']['properties']['expected_revision'])
    if kind=='event':
        for field in ('memory_status','extraction_status'):
            value['properties'].pop(field,None)
            if field in value.get('required',[]):value['required'].remove(field)
        fields={'action':{'type':'string','enum':['create']},'value':value}
        required=['action','value']
    elif kind=='knowledge':
        entry=copy.deepcopy(value['properties']['entries']['items'])
        for field in ('entry_id','status'):
            entry['properties'].pop(field,None)
            if field in entry.get('required',[]):entry['required'].remove(field)
        fields={'action':{'type':'string','enum':['create','revoke']},'value':entry,
                'entry_id':ident,'expected_revision':revision}
        required=['action']
    else:
        fields={'id':ident,'expected_revision':revision,'action':{'type':'string','enum':['apply','delete'],'default':'apply'},'value':value}
        required=['id','expected_revision']
    if kind in ('event','knowledge'):
        fields['corrects_failures']={'type':'array','minItems':1,'maxItems':20,'items':{'type':'string','minLength':68,'maxLength':68,'description':'同一任务、阶段及工具返回的未解决 failure_id，须完整原样填写。'}}
    descriptions={'corrects_failures':'仅create纠错时填写：当前任务/阶段/工具错误返回的failure_id列表。明确修正这些失败候选；成功仅解决所列失败。不同tool call可关联。新候选省略；回执重试不解决其他失败。', 'action':'允许动作见枚举；事件仅create，知识create/revoke，人物apply/delete。','value':'create或apply必填的内容；revoke/delete省略。人物apply必须保留历史条目。','id':'人物稳定ID；仅人物更新使用，须先精确读取。','entry_id':'仅知识revoke，来自精确读取的目标条目ID。','expected_revision':'先精读返回的聚合revision；新增人物为0，知识撤销使用所属集合revision。冲突须重读。'}
    for field,schema in fields.items():schema['description']=descriptions[field]
    return {'type':'object','properties':fields,'required':required,'additionalProperties':False}


def external_operation(example):
    if 'parameters' in example:return copy.deepcopy(example['parameters'])
    value=copy.deepcopy(example['value']);action=value.pop('action','apply');sources=value.pop('sources',None)
    args={k:example[k] for k in ('id','expected_revision')}
    args['action']=action
    if action!='delete':args['value']=value
    if sources is not None:args['sources']=[{k:v for k,v in item.items() if k!='kind'} for item in sources]
    return args


def normalize_write(tool,args):
    kind=WRITE_TOOLS[tool]
    if isinstance(args,dict) and args.get('action','apply') not in write_schema(kind)['properties']['action']['enum']:
        raise ValueError('unsupported_action')
    check(write_schema(kind),args,'operation')
    action=args.get('action','apply')
    if kind=='event':
        validate_value(kind,args['value'])
        return dict(kind=kind,action=action,value=args['value'],**({'corrects_failures':args['corrects_failures']} if 'corrects_failures' in args else {}))
    if kind=='knowledge':
        if action=='create':
            if set(args)-{'corrects_failures'}!={'action','value'}:raise ValueError('create_requires_value_only')
            validate_value(kind,{'entries':[args['value']]})
        elif set(args)!={'action','entry_id','expected_revision'}:
            raise ValueError('revoke_requires_entry_and_revision')
        return dict(args,kind=kind)
    if action=='delete':
        if 'value' in args:raise ValueError('delete_omits_value')
        value={'action':'delete'}
    else:
        if 'value' not in args:raise ValueError('value_required_for_apply')
        value=dict(args['value'],action=action)
    normalized=dict(kind=kind,id=args['id'],expected_revision=args['expected_revision'],value=value)
    validate_operation(normalized)
    return normalized


def prompt_contract(kind):
    return {'tool':f'apply_{kind}_memory','parameters':write_schema(kind),'rules':CONTRACT['rules'],
            'semantics':CONTRACT['notes'],'examples':[external_operation(e) for e in CONTRACT['examples'] if e['kind']==kind]}
