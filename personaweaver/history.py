"""认证后的作用域历史目录和原生查询；不保存第二份历史正文。"""
from .control import identity


def view(app, query):
    key=identity(query['bot_id'],query['scope_type'],query['scope_id'])
    scope=app.control.scope(key)
    with app.db.transaction(read_only=True) as c:
        items={r['session_id']:dict(r,role='main',parent=None) for r in c.execute('SELECT session_id,epoch,generation FROM recall_epochs WHERE scope=?',(key,))}
        items[scope['session_id']]=dict(session_id=scope['session_id'],epoch=scope['epoch'],generation=scope['generation'],role='main',parent=None)
        for r in c.execute('SELECT t.child_session AS session_id,t.epoch,j.generation,j.session_id AS parent,j.operation_id AS job_id,j.status FROM extraction_tasks t JOIN jobs j ON j.operation_id=t.job_id WHERE j.scope=?',(key,)):
            items[r['session_id']]=dict(r,role='extraction')
        # 候选可能尚未提交，也应能诊断其持久历史。
        for r in c.execute('SELECT new_session AS session_id,old_epoch+1 AS epoch,old_generation+1 AS generation,old_session AS parent,job_id,status FROM rotations WHERE scope=?',(key,)):
            items.setdefault(r['session_id'],dict(r,role='rotation_candidate'))
        session=query.get('session')
        if not session:return dict(sessions=list(items.values()),current=scope['session_id'])
        if session not in items:raise PermissionError('session_outside_scope')
        deliveries=[dict(r) for r in c.execute('SELECT * FROM deliveries WHERE session_id=? ORDER BY rowid',(session,))]
        commits=[dict(r) for r in c.execute('SELECT e.* FROM extraction_commits e JOIN extraction_tasks t ON t.job_id=e.job_id WHERE t.child_session=?',(session,))]
        loads=[dict(r) for r in c.execute('SELECT * FROM recall_loads WHERE session_id=?',(session,))]
    args={k:int(query[k]) for k in ('offset','boundary','limit','attachment_seq','image_index','context_offset') if k in query}
    if 'type' in query:args['type']=query['type']
    # 只调用原生只读句柄；创建管理进程不等于恢复agent或发出模型请求。
    result=app._ensure_dsh().request('session_history',session=session,**args)
    return dict(result,session=items[session],deliveries=deliveries,commits=commits,loads=loads,tool_links=tool_links(app,key,session,result.get('events',[])),
                notice='管理员可访问所有已配置域；session 必须属于所选域。内部 assistant 不等于发送。发送状态以查询时的交付账本为准（不冻结于历史游标），unknown 不重发。')


def tool_links(app,key,session,events):
    """用真实工具回执中的产品 ID 关联，所有候选仍须通过 scope 约束。"""
    import json
    links=[]
    for event in events:
        if event['type'] not in ('tool/call','tool/result'):continue
        data=event['data'];call=data.get('callId') or data.get('message',{}).get('toolCallId')
        ids={session+':'+call} if call else set()
        def collect(value):
            if isinstance(value,dict):
                for name,item in value.items():
                    if name in ('delivery_id','batch_id','job_id') and isinstance(item,str):ids.add(item)
                    if name=='text' and isinstance(item,str):
                        try:collect(json.loads(item))
                        except ValueError:pass
                    elif isinstance(item,(dict,list)):collect(item)
            elif isinstance(value,list):
                for item in value:collect(item)
        collect(data)
        deliveries=[];jobs=[];commits=[]
        with app.db.transaction(read_only=True) as c:
            for ident in ids:
                deliveries.extend(dict(r) for r in c.execute('SELECT d.*,r.result_json FROM deliveries d LEFT JOIN delivery_receipts r ON r.operation_id=d.operation_id WHERE d.scope=? AND (d.operation_id=? OR d.operation_id IN (SELECT operation_id FROM send_batch_items WHERE batch_id=?))',(key,ident,ident)))
                jobs.extend(dict(r) for r in c.execute('SELECT j.operation_id,j.status,t.child_session FROM jobs j JOIN extraction_tasks t ON t.job_id=j.operation_id WHERE j.scope=? AND j.operation_id=?',(key,ident)))
                commits.extend(dict(r) for r in c.execute('SELECT e.* FROM extraction_commits e JOIN jobs j ON j.operation_id=e.job_id WHERE j.scope=? AND e.operation_id=?',(key,ident)))
        links.append(dict(seq=event['seq'],call_id=call,deliveries=deliveries,jobs=jobs,commits=commits))
    return links
