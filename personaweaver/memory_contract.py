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
    if typ=='integer' and value<schema.get('minimum',value):raise ValueError('schema_minimum:'+path)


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
    """Each tool owns one concrete content shape; no conditional/union schema routing."""
    value=copy.deepcopy(CONTRACT['values'][kind]);value['properties'].pop('action',None)
    fields={k:copy.deepcopy(CONTRACT['envelope']['properties'][k]) for k in ('id','expected_revision')}
    fields['action']={'type':'string','enum':['apply','delete','merge'] if kind=='event' else ['apply','delete'],'default':'apply',
        'description':'apply: value required, complete replacement. delete: omit value and sources, revoke existing target. merge (event only): value and sources required; atomic source retirement and target write.'}
    fields['value']=dict(value,description='Required for apply/merge; omit for delete. Complete writable content with defaults shown below. Never omit existing profile/knowledge entry IDs; retain revoked history.')
    if kind=='event':
        sources=value_schema(kind,'merge')['properties']['sources'];sources['items']['properties'].pop('kind');sources['items']['required'].remove('kind')
        fields['sources']=dict(sources,description='Required only for merge: distinct event targets excluding destination; read all revisions first. Not provenance.')
    if kind=='knowledge':fields['id']['enum']=['scope']
    return {'type':'object','properties':fields,'required':['id','expected_revision'],'additionalProperties':False}


def external_operation(example):
    value=copy.deepcopy(example['value']);action=value.pop('action','apply');sources=value.pop('sources',None)
    args={k:example[k] for k in ('id','expected_revision')}
    args['action']=action
    if action!='delete':args['value']=value
    if sources is not None:args['sources']=[{k:v for k,v in item.items() if k!='kind'} for item in sources]
    return args


def normalize_write(tool,args):
    kind=WRITE_TOOLS[tool];check(write_schema(kind),args,'operation')
    action=args.get('action','apply')
    if action=='delete':
        if 'value' in args or 'sources' in args:raise ValueError('delete_omits_value_and_sources')
        value={'action':'delete'}
    else:
        if 'value' not in args:raise ValueError('value_required_for_'+action)
        value=dict(args['value'],action=action)
        if action=='merge':
            if 'sources' not in args:raise ValueError('merge_sources_required')
            value['sources']=[dict(x,kind='event') for x in args['sources']]
        elif 'sources' in args:raise ValueError('sources_only_for_merge')
    normalized=dict(kind=kind,id=args['id'],expected_revision=args['expected_revision'],value=value)
    validate_operation(normalized)
    return normalized


def prompt_contract(kind):
    return {'tool':f'apply_{kind}_memory','parameters':write_schema(kind),'rules':CONTRACT['rules'],
            'semantics':CONTRACT['notes'],'examples':[external_operation(e) for e in CONTRACT['examples'] if e['kind']==kind]}
