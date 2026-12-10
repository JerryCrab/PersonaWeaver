"""Stable persona identities and immutable audit, inside the caller's write transaction."""
import json
import uuid
from .storage import encode, now, Conflict

EDITABLE = ('性格', '说话风格', '兴趣话题')


def structure(value, revision, previous=None, ids=None):
    if ids is not None and (not isinstance(ids,dict) or set(ids)!=set(value) or any(not isinstance(v,list) for v in ids.values())):raise ValueError('persona_identity_shape')
    sections=[]; used=set()
    old={s['name']:s for s in (previous or {}).get('sections',[])}
    for name,item in value.items():
        texts=item if isinstance(item,list) else [item]
        prior=old.get(name,{}).get('entries',[])
        selected=[]
        for i,text in enumerate(texts):
            ident=None
            if ids is not None:
                supplied=ids.get(name,[])
                if len(supplied)!=len(texts):raise ValueError('persona_identity_shape')
                ident=supplied[i]
                if ident is not None and ident not in {e['id'] for e in prior}:raise ValueError('persona_identity_unknown')
            else:
                # Legacy text editor/import: exact matches survive moves; remaining edits
                # retain the corresponding old slot only when it is not matched elsewhere.
                ident=next((e['id'] for e in prior if e['text']==text and e['id'] not in used),None)
                if ident is None and i<len(prior) and prior[i]['id'] not in used and prior[i]['text'] not in texts:
                    ident=prior[i]['id']
            ident=ident or 'pe_'+uuid.uuid4().hex
            if ident in used:raise ValueError('persona_identity_duplicate')
            used.add(ident);selected.append(dict(id=ident,text=text))
        sections.append(dict(name=name,type='list' if isinstance(item,list) else 'text',editable=name in EDITABLE,entries=selected))
    return dict(schema_version=2,revision=revision,sections=sections)


def value_of(s):
    return {x['name']: [e['text'] for e in x['entries']] if x['type']=='list' else x['entries'][0]['text'] for x in s['sections']}


def diff(before,after):
    def entries(s):return {e['id']:dict(category=x['name'],position=i,text=e['text']) for x in s['sections'] for i,e in enumerate(x['entries'])}
    a,b=entries(before),entries(after)
    return [dict(id=k,action='add' if k not in a else 'delete' if k not in b else 'modify',before=a.get(k),after=b.get(k)) for k in dict.fromkeys([*a,*b]) if a.get(k)!=b.get(k)]


def migrate(c):
    for row in c.execute('SELECT * FROM persona_versions ORDER BY bot_id,revision').fetchall():
        if c.execute('SELECT 1 FROM persona_structures WHERE bot_id=? AND revision=?',(row['bot_id'],row['revision'])).fetchone():continue
        last=c.execute('SELECT structure_json FROM persona_structures WHERE bot_id=? AND revision<? ORDER BY revision DESC LIMIT 1',(row['bot_id'],row['revision'])).fetchone()
        previous=json.loads(last[0]) if last else None
        s=structure(json.loads(row['value_json']),row['revision'],previous)
        c.execute('INSERT INTO persona_structures VALUES(?,?,?,?,?,?,?,?)',(row['bot_id'],row['revision'],encode(s),'legacy' if last else 'initialization',previous['revision'] if previous else None,encode(dict(operations=[],diff=diff(previous or {'sections':[]},s))),None,row['created_at']))


def snapshot(c,bot,revision):
    row=c.execute('SELECT structure_json FROM persona_structures WHERE bot_id=? AND revision=?',(bot,revision)).fetchone()
    if not row:raise ValueError('persona_version_missing')
    return json.loads(row[0])


def commit(c,bot,value,revision,*,source='manual',ids=None,restored=None,operations=None,job=None):
    from .persona import validate
    validate(value)
    row=c.execute('SELECT revision FROM bot_personas WHERE bot_id=?',(bot,)).fetchone()
    if type(revision) is not int or not row or row[0]!=revision:raise Conflict('persona_revision_conflict')
    before=snapshot(c,bot,revision)
    after=structure(value,revision+1,before,ids) if restored is None else {**restored,'revision':revision+1}
    if value_of(after)!=value:raise ValueError('persona_structure_value_mismatch')
    if c.execute('UPDATE bot_personas SET revision=?,value_json=?,updated_at=? WHERE bot_id=? AND revision=?',(revision+1,encode(value),now(),bot,revision)).rowcount!=1:raise Conflict('persona_revision_conflict')
    c.execute('INSERT INTO persona_versions VALUES(?,?,?,?)',(bot,revision+1,encode(value),now()))
    c.execute('INSERT INTO persona_structures VALUES(?,?,?,?,?,?,?,?)',(bot,revision+1,encode(after),source,revision,encode(dict(operations=operations or [],diff=diff(before,after))),job,now()))
    return after


def validate_structure(s,value=None):
    from .persona import validate
    if not isinstance(s,dict) or set(s)!={'schema_version','revision','sections'} or s['schema_version']!=2 or type(s['revision']) is not int or s['revision']<1 or not isinstance(s['sections'],list):raise ValueError('persona_structure_invalid')
    names=set();ids=set()
    for section in s['sections']:
        if not isinstance(section,dict) or set(section)!={'name','type','editable','entries'}:raise ValueError('persona_structure_section')
        name=section['name']
        if not isinstance(name,str) or name in names or section['type'] not in ('list','text') or type(section['editable']) is not bool or section['editable']!=(name in EDITABLE):raise ValueError('persona_structure_section')
        names.add(name)
        if not isinstance(section['entries'],list) or (section['type']=='text' and len(section['entries'])!=1):raise ValueError('persona_structure_entries')
        for e in section['entries']:
            if not isinstance(e,dict) or set(e)!={'id','text'} or not isinstance(e['id'],str) or not __import__('re').fullmatch(r'pe_[a-f0-9]{32}',e['id']) or e['id'] in ids:raise ValueError('persona_structure_id')
            ids.add(e['id'])
    result=value_of(s);validate(result)
    if value is not None and result!=value:raise ValueError('persona_structure_value_mismatch')
    return s
