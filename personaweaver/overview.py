"""单 bot 管理目录；批量作用域与配置通过既有持久切换协议共同恢复。"""
import copy
import uuid
from .storage import Conflict, encode, fingerprint, now
from .control import identity
from .config_switch import require_idle, require_settled, finish, reset_scope


def catalog(app, c=None):
    if c is None:
        with app.db.transaction(read_only=True) as connection:return catalog(app,connection)
    cfg=app.config.snapshot()
    rows=[dict(r) for r in c.execute('SELECT s.*,a.scope IS NOT NULL AS archived FROM scopes s LEFT JOIN archived_scopes a ON a.scope=s.scope ORDER BY s.bot_id,s.scope_type,s.scope_id')]
    bot=cfg['value']['napcat']['bot_id']
    bots=sorted({r['bot_id'] for r in rows})
    if not bot and len(bots)==1:bot=bots[0]
    if bot and bot not in bots:bots.insert(0,bot)
    for r in rows:r['readonly']=bool(r['archived'] or r['bot_id']!=bot)
    return dict(bot_id=bot,bots=bots,scopes=rows,master_accounts=cfg['value']['permissions']['master_accounts'],
                revision=fingerprint([cfg['revision'],rows]),config_revision=cfg['revision'])


def save(app, actor, body):
    bot=body.get('bot_id');rows=body.get('scopes');masters=body.get('master_accounts')
    if not isinstance(bot,str) or not bot.strip() or bot!=bot.strip() or len(bot)>128:raise ValueError('invalid_bot_id')
    if not isinstance(rows,list) or len(rows)>500:raise ValueError('invalid_scope_list')
    if not isinstance(masters,list) or not masters or len(masters)>100 or any(not isinstance(x,str) or not x.strip() or len(x)>128 for x in masters) or len(set(masters))!=len(masters):raise ValueError('invalid_master_accounts')
    if actor['master_account'] not in masters:raise Conflict('keep_current_administrator_required')
    keys=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'scope_type','scope_id','adapter','enabled','silent'}:raise ValueError('invalid_scope_fields')
        if not isinstance(row['scope_id'],str) or not row['scope_id'].strip() or row['scope_id']!=row['scope_id'].strip() or len(row['scope_id'])>128:raise ValueError('invalid_scope_id')
        key=identity(bot,row['scope_type'],row['scope_id'])
        if key in keys:raise ValueError('duplicate_scope')
        keys.add(key)
        if row['adapter'] not in ('napcat','olivos','test') or type(row['enabled']) is not bool or type(row['silent']) is not bool:raise ValueError('invalid_scope_configuration')
    with app.state_lock:
        with app.config.lock:
            require_settled(app);require_idle(app)
            snapshot=app.config.snapshot();target=copy.deepcopy(snapshot['value'])
            with app.db.transaction() as c:
                if c.execute("SELECT 1 FROM jobs WHERE status='running' LIMIT 1").fetchone():raise Conflict('pending_execution_or_delivery')
                previous=catalog(app,c)
                if body.get('revision')!=previous['revision']:raise Conflict('overview_revision_conflict')
                changed=bool(previous['bot_id'] and previous['bot_id']!=bot or any(r['bot_id']!=bot and not r['archived'] for r in previous['scopes']))
                if changed and body.get('confirm_bot_change') is not True:raise Conflict('explicit_bot_change_confirmation_required')
                if changed and any(r['enabled'] or not r['silent'] for r in rows):raise Conflict('new_bot_scopes_must_be_disabled_and_silent')
                if changed:
                    target['napcat']['enabled']=False;target['bridge']['enabled']=False
                target['napcat']['bot_id']=bot;target['permissions']['master_accounts']=masters
                for old in previous['scopes']:
                    if old['scope'] not in keys and not old['archived']:
                        # 退役保留原 session/history；generation 阻止旧任务再次写入。
                        c.execute('INSERT OR IGNORE INTO archived_scopes VALUES(?)',(old['scope'],))
                        c.execute('UPDATE scopes SET enabled=0,silent=1,generation=generation+1 WHERE scope=?',(old['scope'],))
                        c.execute("UPDATE inputs SET status='failed',error='scope_archived' WHERE scope=? AND status IN ('queued','uncertain')",(old['scope'],))
                        c.execute("UPDATE jobs SET status='cancelled',error='scope_archived' WHERE scope=? AND status!='complete'",(old['scope'],))
                        c.execute("UPDATE obligations SET status='forbidden' WHERE scope=? AND status='pending'",(old['scope'],))
                        c.execute("UPDATE retirement_operations SET status='cancelled',error='scope_archived' WHERE scope=? AND status!='complete'",(old['scope'],))
                        c.execute("UPDATE rotations SET status='cancelled',error='scope_archived' WHERE scope=? AND status!='complete'",(old['scope'],))
                for row in rows:
                    key=identity(bot,row['scope_type'],row['scope_id'])
                    if c.execute('SELECT 1 FROM archived_scopes WHERE scope=?',(key,)).fetchone():
                        reset_scope(c,key,'scope_reactivated');c.execute('DELETE FROM archived_scopes WHERE scope=?',(key,))
                    app.control.configure_scope(bot,**row,connection=c)
                c.execute('INSERT INTO configuration_switches VALUES(?,?,?,?,?)',(uuid.uuid4().hex,snapshot['revision'],encode(target),'prepared',now()))
            finish(app)
        if changed or target['napcat']!=snapshot['value']['napcat']:app.apply_connections()
        app.refresh_host_policy()
        return catalog(app)


def writable(app, bot, scope_type=None, scope_id=None):
    """历史目录可读，管理写操作不能借旧选择器激活别的 bot 或已移除域。"""
    current=app.config.get()['napcat']['bot_id']
    if current and bot!=current:raise PermissionError('historical_bot_read_only')
    if scope_type is not None:
        with app.db.transaction(read_only=True) as c:
            if c.execute('SELECT 1 FROM archived_scopes WHERE scope=?',(identity(bot,scope_type,scope_id),)).fetchone():raise PermissionError('archived_scope_read_only')
