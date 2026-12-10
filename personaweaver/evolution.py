"""One-shot evolution barrier: durable input, atomic OCC, no proposal retries."""
import copy
import json
import re
import uuid
from .storage import encode, fingerprint, now, Conflict
from .persona_history import EDITABLE, snapshot, value_of, commit
from .persona import validate

TERMINAL=('applied','no_change','conflict','rejected','skipped_budget','interrupted','failed','no_submission')


def finish(c,job,status,result=None):
    result=result or dict(status=status)
    c.execute('UPDATE persona_evolutions SET status=?,result_json=?,updated_at=? WHERE job_id=?',(status,encode(result),now(),job))
    c.execute("UPDATE extraction_stages SET status='complete',outcome=? WHERE job_id=? AND phase='evolution'",(status,job))
    c.execute("UPDATE rotations SET status='ready' WHERE job_id=? AND status='extracting'",(job,))
    return result


def prepare(app,c,job,bot,cursor):
    if c.execute('SELECT 1 FROM persona_evolutions WHERE job_id=?',(job['operation_id'],)).fetchone():return
    app.personas.initialize(bot,c)
    revision=c.execute('SELECT revision FROM bot_personas WHERE bot_id=?',(bot,)).fetchone()[0]
    templates=app.prompts.freeze('evolution:'+job['operation_id'],c)
    versions=json.loads(c.execute('SELECT versions_json FROM prompt_bindings WHERE owner=?',('evolution:'+job['operation_id'],)).fetchone()[0])
    c.execute('INSERT INTO persona_evolutions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(job['operation_id'],bot,job['child_session'],revision,encode(snapshot(c,bot,revision)),cursor,encode(dict(text=templates['persona_evolution'],revision=versions['persona_evolution'])),'pending',None,None,'{}','{}',now(),now()))
    c.execute("INSERT INTO extraction_stages(job_id,position,phase) SELECT ?,coalesce(max(position),-1)+1,'evolution' FROM extraction_stages WHERE job_id=?",(job['operation_id'],job['operation_id']))


def batch(original,args):
    if not isinstance(args,dict) or set(args)!={'expected_revision','operations'}:raise ValueError('evolution_fields')
    ops=args['operations']
    if not isinstance(ops,list) or len(ops)>6:raise ValueError('evolution_operation_limit')
    result=copy.deepcopy(original);sections={s['name']:s for s in result['sections']}
    counts={k:0 for k in EDITABLE};seen=set();added=[]
    for index,op in enumerate(ops):
        if not isinstance(op,dict):raise ValueError('evolution_operation')
        action=op.get('action');category=op.get('category')
        if action not in ('add','modify','delete') or category not in EDITABLE:raise ValueError('evolution_category_or_action')
        fields={'action','category'}|({'text'} if action=='add' else {'id'} if action=='delete' else {'id','text'})
        if set(op)!=fields:raise ValueError('evolution_operation_fields')
        counts[category]+=1
        if counts[category]>2:raise ValueError('evolution_category_limit')
        entries=sections[category]['entries']
        if action!='delete':
            text=op['text']
            if not isinstance(text,str) or not text.strip() or len(text)>1000:raise ValueError('evolution_text')
            # Memory prompts and job_validation use [人物:ID]. Reject its
            # prefix too, so an incomplete marker cannot bypass this boundary.
            if re.search(r'\[CQ:|\[(?:人物|person)[:：]|\b(?:QQ|qq|user_id|person_id|member_id)\s*[:：=]?\s*\d+|@\S+|\b\d{5,}\b',text):raise ValueError('evolution_member_marker')
        if action=='add':
            ident='pe_'+uuid.uuid4().hex;entries.append(dict(id=ident,text=text));added.append(dict(index=index,id=ident))
        else:
            ident=op['id']
            if not isinstance(ident,str) or ident in seen:raise ValueError('evolution_duplicate_id')
            entry=next((e for e in entries if e['id']==ident),None)
            if entry is None:raise ValueError('evolution_unknown_or_cross_category_id')
            seen.add(ident)
            if action=='delete':entries.remove(entry)
            else:entry['text']=text
    validate(value_of(result))
    return result,counts,added


def apply(app,session,args,operation):
    with app.db.transaction() as c:
        row=c.execute('SELECT e.*,j.scope,j.session_id AS parent,j.generation,j.status AS job_status,j.phase FROM persona_evolutions e JOIN jobs j ON j.operation_id=e.job_id WHERE e.session_id=?',(session,)).fetchone()
        if not row:raise PermissionError('evolution_binding_required')
        # Only the original bound child can retrieve its committed receipt.
        digest=fingerprint(args)
        if row['operation_id']==operation:
            if row['fingerprint']!=digest:raise Conflict('evolution_operation_conflict')
            return json.loads(row['result_json'])
        if row['status'] in TERMINAL:return dict(status='stage_closed')
        current=c.execute('SELECT * FROM scopes WHERE scope=?',(row['scope'],)).fetchone()
        if row['status']!='running' or row['job_status']!='running' or row['phase']!='evolution' or not current or not current['enabled'] or (current['session_id'],current['generation'])!=(row['parent'],row['generation']):raise PermissionError('evolution_stage_denied')
        c.execute('UPDATE persona_evolutions SET operation_id=?,fingerprint=?,proposal_json=? WHERE job_id=?',(operation,digest,encode(args),row['job_id']))
        revision=c.execute('SELECT revision FROM bot_personas WHERE bot_id=?',(row['bot_id'],)).fetchone()[0]
        if not isinstance(args,dict) or type(args.get('expected_revision')) is not int:
            return finish(c,row['job_id'],'rejected',dict(status='rejected',reason='evolution_revision_required'))
        if args['expected_revision']!=row['input_revision'] or revision!=row['input_revision']:
            return finish(c,row['job_id'],'conflict',dict(status='conflict',revision=revision))
        original=json.loads(row['input_json'])
        try:after,counts,added=batch(original,args)
        except (ValueError,TypeError,KeyError) as error:
            return finish(c,row['job_id'],'rejected',dict(status='rejected',reason=str(error) if isinstance(error,ValueError) else 'evolution_invalid_batch'))
        if after['sections']==original['sections']:
            return finish(c,row['job_id'],'no_change',dict(status='no_change',revision=revision,counts=counts,new_ids=[]))
        commit(c,row['bot_id'],value_of(after),revision,source='evolution',restored=after,operations=args['operations'],job=row['job_id'])
        return finish(c,row['job_id'],'applied',dict(status='applied',revision=revision+1,counts=counts,new_ids=added))


def run(app,job,dsh):
    ident=job['operation_id']
    with app.db.transaction() as c:
        row=c.execute('SELECT * FROM persona_evolutions WHERE job_id=?',(ident,)).fetchone()
        if row['status'] in TERMINAL:return
        if row['status']!='pending':finish(c,ident,'interrupted');return
        c.execute("UPDATE persona_evolutions SET status='running',updated_at=? WHERE job_id=?",(now(),ident))
        data=dict(persona=json.loads(row['input_json']),instruction=json.loads(row['prompt_json'])['text'],cursor=row['cursor'])
    status='failed';result={}
    try:
        result=dsh.request('evolve',session=job['child_session'],data=data)
        status=result.get('status','no_submission')
        if status not in TERMINAL:status='no_submission'
    finally:
        with app.db.transaction() as c:
            row=c.execute('SELECT status FROM persona_evolutions WHERE job_id=?',(ident,)).fetchone()
            if row[0] not in TERMINAL:
                if result.get('proposal') is not None:c.execute('UPDATE persona_evolutions SET proposal_json=? WHERE job_id=?',(encode(dict(raw_arguments=result['proposal'])),ident))
                finish(c,ident,status)
