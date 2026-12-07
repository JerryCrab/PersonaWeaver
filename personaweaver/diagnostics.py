"""Allowlisted metadata only; management turns are not reported as HTTP call counts."""
import json
import time
from .storage import encode, now
from .control import identity


def request(app, dsh, phase, session, input_seq, **args):
    started=time.monotonic(); status='uncertain'; code='runtime_request_failed'; events=[]
    with app.db.transaction() as c:
        diagnostic_id=c.execute('INSERT INTO runtime_diagnostics(session_id,input_seq,phase,status,elapsed_ms,error_code,events_json,created_at) VALUES(?,?,?,?,?,?,?,?)',
                                (session,input_seq,phase,'running',0,'','[]',now())).lastrowid
    cursor=None
    try:
        before=dsh.request('diagnostics',session=session,after=0,cursor_only=True,timeout=5)
        cursor=before.get('cursor',0) if isinstance(before,dict) else None
    except Exception: pass
    try:
        result=dsh.request(phase,session=session,**args)
        status='paused' if result.get('status')=='budget_paused' else 'complete';code=result.get('reason','hard_watermark') if status=='paused' else ''
        return result
    except Exception as error:
        from .budgets import ERROR_CODES
        if str(error) in ERROR_CODES:code=str(error)
        raise
    finally:
        try:
            events=dsh.request('diagnostics',session=session,after=cursor,timeout=5)['events'] if cursor is not None else []
            if not isinstance(events,list): events=[]
        except Exception: events=[]
        if code=='runtime_request_failed' and any(e.get('type')=='turn/end' and e.get('reason')=='error' for e in events):
            status='failed';code='model_turn_error'
        # Driver emits the closed metadata schema; never persist request/result bodies here.
        with app.db.transaction() as c:
            c.execute('UPDATE runtime_diagnostics SET status=?,elapsed_ms=?,error_code=?,events_json=? WHERE id=?',
                      (status,int((time.monotonic()-started)*1000),code,encode(events),diagnostic_id))



def view(app, query):
    key=identity(query['bot_id'],query['scope_type'],query['scope_id'])
    before=int(query.get('before',2**63-1))
    with app.db.transaction(read_only=True) as c:
        rows=c.execute('SELECT d.* FROM runtime_diagnostics d JOIN inputs i ON i.seq=d.input_seq WHERE i.scope=? AND d.id<? ORDER BY d.id DESC LIMIT 100',(key,before)).fetchall()
        items=[]
        for row in rows:
            item=dict(row);item['events']=json.loads(item.pop('events_json'))
            ids=[item['session_id']+':'+e['call_id'] for e in item['events'] if e.get('type')=='tool/call' and e.get('call_id')]
            item['deliveries']=[dict(r) for ident in ids for r in c.execute('SELECT operation_id,generation,status,platform_message_id,created_at FROM deliveries WHERE scope=? AND operation_id=?',(key,ident))]
            items.append(item)
    return {'items':items,'next_before':items[-1]['id'] if len(items)==100 else None,
            'semantics':'Each row is a coordinator prompt/reminder execution, not an HTTP request count. Events are actual dsh settlements; absent events are unavailable.',
            'unavailable':['HTTP request IDs/status and exact network latency','unreported tokens/cost/cache hits','pre-T6 diagnostics','request/output bodies intentionally excluded'],
            'export_scope':'this page, at most 100 executions'}
