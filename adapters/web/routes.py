"""v4 闭集 typed API；不保留聊天命令转发路由。"""
from urllib.parse import urlsplit, parse_qs


def dispatch(service, auth, method, path, actor, body, headers):
    parsed = urlsplit(path)
    query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
    route = parsed.path
    if route == '/api/auth/me' and method == 'GET':
        return 200, actor
    if route == '/api/overview':
        from ...personaweaver.overview import catalog,save
        if method == 'GET':return 200,catalog(service.app)
        if method == 'PUT':
            result=save(service.app,actor,body);service.audit(actor,'overview_batch')
            return 200,result
    if route == '/api/assets' and method == 'POST':
        from ...personaweaver import assets
        action=body['action']
        if action=='export':return 200,assets.export(service.app,body.get('bot_id'),body['sections'])
        if action=='preview':return 200,assets.preview(service.app,body)
        if action=='apply':
            result=assets.apply(service.app,body);service.audit(actor,'asset_import');return 200,result
        raise ValueError('invalid_asset_action')
    if route == '/api/status' and method == 'GET':
        return 200, service.status(actor)
    if route == '/api/scope' and method == 'GET':
        from ...personaweaver.control import identity
        from ...personaweaver.storage import fingerprint
        key=identity(query['bot_id'],query['scope_type'],query['scope_id'])
        with service.app.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM scopes WHERE scope=?',(key,)).fetchone()
        value=dict(row) if row else None
        return 200,dict(value=value,revision=fingerprint(value) if value else None)
    if route == '/api/prompts':
        if method == 'GET':return 200,service.app.prompts.get()
        if method == 'PUT':
            result=service.app.prompts.save(body['name'],body['text'],body['revision'])
            service.audit(actor,'prompt_save')
            return 200,result
    if route == '/api/context-head' and method == 'GET':
        from ...personaweaver.context_head import preview
        return 200,preview(service.app,query)
    if route == '/api/requests' and method == 'GET':
        from ...personaweaver.request_evidence import view
        return 200,view(service.app,query)
    if route == '/api/history' and method == 'GET':
        from ...personaweaver.history import view
        return 200,view(service.app,query)
    if route == '/api/model-check' and method == 'POST':
        from ...personaweaver.model_check import check
        result=check(service.app.config.get()['model'],service.app.prompts.current('connection_check'))
        service.app.model_validation=result
        service.audit(actor,'model_connection_check')
        return 200,result
    if route == '/api/jobs':
        from ...personaweaver.control import identity
        if method == 'GET':
            return 200, service.app.jobs.view(identity(query['bot_id'],query['scope_type'],query['scope_id']))
        if method == 'POST':
            from ...personaweaver.overview import writable
            if body.get('action') == 'retry':
                job=service.app.jobs.get(body['job_id']);scope=service.app.control.scope(job['scope'])
                writable(service.app,scope['bot_id'],scope['scope_type'],scope['scope_id'])
                result=service.app.jobs.retry(body['job_id'])
            else:
                writable(service.app,body['bot_id'],body['scope_type'],body['scope_id'])
                row=service.app.control.scope(identity(body['bot_id'],body['scope_type'],body['scope_id']))
                result=service.app.jobs.request(row['session_id'],{k:body[k] for k in ('kind','instruction','target_person_id') if k in body},body['operation_id'],manual=True)
            service.audit(actor,'memory_job')
            return 200,result
    if route == '/api/context' and method == 'GET':
        from ...personaweaver.context_view import view
        return 200, view(service.app, query)
    if route == '/api/diagnostics' and method == 'GET':
        from ...personaweaver.diagnostics import view
        return 200, view(service.app, query)
    if route == '/api/persona/history' and method == 'GET':
        return 200,service.app.personas.versions(query['bot_id'])
    if route == '/api/persona/rollback' and method == 'POST':
        from ...personaweaver.overview import writable
        with service.app.state_lock:
            writable(service.app,body['bot_id'])
            result=service.app.personas.rollback(body['bot_id'],body['target_revision'],body['revision'],body.get('preview') is True)
        service.audit(actor,'persona_rollback_preview' if body.get('preview') else 'persona_rollback')
        return 200,result
    if route == '/api/persona':
        if method == 'GET':
            return 200, dict(service.app.personas.get(query['bot_id']),imports=service.app.personas.legacy())
        if method == 'PUT':
            from ...personaweaver.overview import writable
            with service.app.state_lock:
                writable(service.app,body['bot_id'])
                result=service.app.personas.save(body['bot_id'],body['value'],body['revision'],body.get('ids'))
            service.audit(actor,'persona_save')
            return 200,result
        if method == 'POST':
            from ...personaweaver.overview import writable
            with service.app.state_lock:
                writable(service.app,body['bot_id'])
                result=service.app.personas.confirm_legacy(body['bot_id'],body['operation_id'],body['revision'])
            service.audit(actor,'persona_import')
            return 200,result
    if route == '/api/config':
        if method == 'GET':
            return 200, service.config(actor)
        if method == 'PUT':
            return 200, service.save_config(actor, body, headers.get('If-Match', '').strip('"'))
    if route == '/api/control' and method == 'POST':
        return 200, service.control(actor, body)
    if route == '/api/test' and method == 'POST':
        return 200, service.test(actor, body)
    if route == '/api/memory':
        if method == 'GET':
            return 200, service.memories(actor, query)
    return 404, {'error': 'not_found'}
