"""Durable manual reset + configuration switch; no automatic rotation or history rewriting."""
import json
import uuid
from .config import validate, DEFAULT
from .storage import Conflict, encode, fingerprint, now


def pending(app):
    with app.db.transaction(read_only=True) as c:
        row=c.execute("SELECT * FROM configuration_switches WHERE status='prepared'").fetchone()
        return dict(row) if row else None


def require_settled(app):
    if pending(app): raise Conflict('configuration_switch_pending_resume_required')


def require_idle(app):
    if app.config.get()['enabled'] or any(not f.done() for f in [*app.active.values(), *getattr(app,'job_active',{}).values()]):
        raise Conflict('pause_and_wait_for_idle_required')
    with app.db.transaction(read_only=True) as c:
        if (c.execute("SELECT 1 FROM deliveries WHERE status='pending' LIMIT 1").fetchone()
                or c.execute("SELECT 1 FROM inputs WHERE status='running' LIMIT 1").fetchone()
                or c.execute("SELECT 1 FROM retirement_operations WHERE status='running' LIMIT 1").fetchone()):
            raise Conflict('pending_execution_or_delivery')


def reset_scope(c, key, reason):
    from .evolution import finish
    for e in c.execute("SELECT e.job_id FROM persona_evolutions e JOIN jobs j ON j.operation_id=e.job_id WHERE j.scope=? AND e.status IN ('pending','running')",(key,)).fetchall():finish(c,e[0],'interrupted')
    # New empty epoch and cleanup intent commit together. The collector installs
    # the successor's native session before releasing registered old images.
    c.execute("INSERT OR IGNORE INTO media_cleanup SELECT session_id,'pending','' FROM scopes WHERE scope=?",(key,))
    c.execute("INSERT OR IGNORE INTO media_cleanup SELECT new_session,'pending','' FROM rotations WHERE scope=? AND status!='complete'",(key,))
    # Retired epochs never remain eligible for recall recovery or model writes.
    c.execute("UPDATE rotations SET status='cancelled',error=? WHERE scope=? AND status!='complete'",(reason,key))
    c.execute('DELETE FROM scope_pressure WHERE scope=?',(key,))
    c.execute("UPDATE input_continuations SET status='cancelled' WHERE input_seq IN (SELECT seq FROM inputs WHERE scope=?)",(key,))
    c.execute("UPDATE jobs SET status='cancelled',error=? WHERE scope=? AND status IN ('queued','running','failed','interrupted')",(reason,key))
    c.execute("UPDATE recall_loads SET status='superseded' WHERE session_id IN (SELECT session_id FROM recall_epochs WHERE scope=?) AND status='active'",(key,))
    c.execute("UPDATE recall_batches SET status='cancelled',plan_json='{}' WHERE session_id IN (SELECT session_id FROM recall_epochs WHERE scope=?) AND status='planned'",(key,))
    c.execute('UPDATE scopes SET session_id=?,generation=generation+1,epoch=epoch+1 WHERE scope=?',('pw-'+uuid.uuid4().hex,key))
    from .persona import Personas
    # 同一事务冻结新 epoch 的人格，保存动作不影响已有 epoch。
    row=c.execute('SELECT session_id,bot_id FROM scopes WHERE scope=?',(key,)).fetchone()
    Personas(None).freeze(row['session_id'],row['bot_id'],c)
    c.execute("UPDATE inputs SET status='failed',error=? WHERE scope=? AND status IN ('queued','running','uncertain')",(reason,key))
    c.execute("UPDATE obligations SET status='forbidden' WHERE scope=? AND status='pending'",(key,))
    c.execute("UPDATE retirement_operations SET status='cancelled' WHERE scope=? AND status IN ('queued','uncertain')",(key,))


def finish(app):
    record=pending(app)
    if not record:return {'status':'settled'}
    # Live process may still hold the old configuration. Never reuse its handles.
    if getattr(app,'dsh',None):
        app.dsh.close();app.dsh=None;app.opened.clear()
    target=json.loads(record['target_json'])
    revision=app.config.snapshot()['revision']
    expected=record['expected_revision']
    legacy=target.pop('persona',None)
    old_shape=json.loads(record['target_json'])
    current=app.config.get()
    if 'protocol' not in old_shape['model']:current['model'].pop('protocol',None)
    from .budgets import upgrade
    for group in ('model','rotation','execution','media','transport'):
        if group not in old_shape:current.pop(group,None)
        elif isinstance(current.get(group),dict):
            current[group]={k:v for k,v in current[group].items() if k in old_shape[group]}
    target=upgrade(target)
    target['model'].setdefault('protocol','openai-responses')
    for key in ('recall','rotation'):
        if key not in old_shape:current.pop(key,None)
        target.setdefault(key,dict(DEFAULT[key]))
    if 'persona' in old_shape and app.config.legacy_persona is not None:current['persona']=app.config.legacy_persona
    if legacy is not None:app.personas.import_legacy(legacy)
    if fingerprint(current)==expected:expected=revision
    if revision != fingerprint(target):
        if revision != expected:raise Conflict('configuration_recovery_conflict')
        app.config.update(target, revision)
    with app.db.transaction() as c:
        c.execute("UPDATE configuration_switches SET status='complete' WHERE operation_id=?",(record['operation_id'],))
    app.model_validation={'status':'not_checked'}
    return {'status':'complete','configuration':app.config.snapshot(),'operation_id':record['operation_id']}


def switch(app, body):
    value=validate(body['value']); operation=body['operation_id']
    if not isinstance(operation,str) or not 1<=len(operation)<=100:raise ValueError('invalid_operation_id')
    if body.get('confirm_reset') is not True:raise ValueError('explicit_context_reset_confirmation_required')
    with app.state_lock, app.config.lock:
        require_idle(app)
        if value['enabled']:raise Conflict('switch_must_remain_paused')
        with app.db.transaction(read_only=True) as c:
            prior=c.execute('SELECT * FROM configuration_switches WHERE operation_id=?',(operation,)).fetchone()
        if prior:
            if prior['target_json']!=encode(value) or prior['expected_revision']!=body['revision']:raise Conflict('operation_id_conflict')
            return finish(app) if prior['status']=='prepared' else {'status':'complete','configuration':app.config.snapshot()}
        require_settled(app)
        old=app.config.snapshot()
        if old['revision']!=body['revision']:raise Conflict('configuration_conflict')
        if any(value[k]!=old['value'][k] for k in value if k not in ('model',)):
            raise ValueError('manual_switch_only_model')
        with app.db.transaction() as c:
            for row in c.execute('SELECT scope FROM scopes').fetchall():reset_scope(c,row[0],'manual_configuration_reset')
            c.execute('INSERT INTO configuration_switches VALUES(?,?,?,?,?)',(operation,body['revision'],encode(value),'prepared',now()))
        # If file update fails the intent remains durable, old bindings invalid, and start is gated.
        return finish(app)
