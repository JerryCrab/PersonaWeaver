import json

"""Authenticated actual surface view, separate from metadata-only diagnostics."""
from .control import identity


def view(app, query):
    scope = app.control.scope(identity(query['bot_id'], query['scope_type'], query['scope_id']))
    session = scope['session_id']
    with app.state_lock:
        # Management IPC serializes behind active turns; do not hold the global
        # lock while waiting for a running model (its tools may require it).
        busy = app.active.get(scope['scope'])
        if busy and not busy.done():
            return {'status': 'busy', 'session_id': session, 'retry': 'after_current_turn'}
        dsh = app._ensure_dsh()
        if session not in app.opened:
            directory = app.root/'dsh'/'sessions'
            if not directory.exists() or not any(session in str(p) for p in directory.rglob('*')):
                return {'status': 'not_started', 'session_id': session}
            dsh.request('open', session=session, resume=True)
            app.opened.add(session)
        result = dsh.request('context', session=session)
    with app.db.transaction(read_only=True) as c:
        state = c.execute('SELECT * FROM recall_epochs WHERE session_id=?', (session,)).fetchone()
        failure = c.execute('SELECT * FROM recall_failures WHERE session_id=?', (session,)).fetchone()
        requests = [dict(operation_id=r['operation_id'],status=r['status'],**json.loads(r['metadata_json'])) for r in c.execute('SELECT * FROM request_metrics WHERE session_id=? ORDER BY rowid DESC LIMIT 100',(session,))]
        loads = [dict(r) for r in c.execute('SELECT * FROM recall_loads WHERE session_id=? ORDER BY surface_seq', (session,))]
    return dict(result, status='ready', session_id=session, epoch=scope['epoch'], generation=scope['generation'],
                requests=requests, recall=dict(state) if state else None, recall_failure=dict(failure) if failure else None, ledger=loads,
                unavailable=['provider_hidden_reasoning','provider_cache_when_not_reported','cost_when_not_reported'],
                notice='实际模型视图含聊天和内部assistant文本，仅授权后台可见；不是已发群消息。原始退场内容仍留在离线审计日志。图片显示本地引用，不导出字节。')
