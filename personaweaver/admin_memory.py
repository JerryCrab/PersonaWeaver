"""Scope-bound manual maintenance. Reset invalidates old sessions before any new input."""
from .control import identity
from .memory import scope_key
from .storage import Conflict


def export_scope(app, scope):
    scope = scope_key(scope)
    with app.db.transaction(read_only=True) as c:
        tables = ('person_profiles','profile_entries','person_memories_long_term','knowledge_memories',
                  'knowledge_entries','event_memories','event_versions')
        return {'schema':12, 'scope':scope, 'tables':{table:[dict(r) for r in c.execute(
            f'SELECT * FROM {table} WHERE bot_id=? AND scope_type=? AND scope_id=?', scope)] for table in tables}}


def maintain(app, body):
    if body['action'] != 'clear_context':raise ValueError('unsupported_maintenance')
    scope=scope_key((body['bot_id'],body['scope_type'],body['scope_id']))
    key=identity(*scope)
    with app.state_lock:
        from .config_switch import require_idle, reset_scope
        require_idle(app)
        with app.db.transaction() as c:
            row=c.execute('SELECT * FROM scopes WHERE scope=?',(key,)).fetchone()
            if not row or row['generation']!=body['expected_generation']:raise Conflict('generation_conflict')
            if 'head_preview' in body:
                from .context_head import preview
                if preview(app,body,c)['preview']!=body['head_preview']:raise Conflict('head_preview_stale')
            reset_scope(c,key,'admin_context_cleared')
    return {'status':'complete','generation':row['generation']+1,
            'retained':'Memory, observations, deliveries, media and offline history remain. Queued inputs and unfinished tasks are cancelled.'}
