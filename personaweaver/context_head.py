CONTEXT_VERSION = 3  # T21：聊天正文白名单、输入身份仅source；旧epoch需显式停机重置。
"""新epoch可信首部；不把旧总结或实时全局身份拼到旧head。"""
import json
from .storage import encode
from .context_payloads import VERSION

def environment(c,session,bot,source=None):
    row=source or c.execute('SELECT * FROM scopes WHERE session_id=?',(session,)).fetchone()
    if row is None:
        row=c.execute('SELECT s.* FROM scopes s JOIN rotations r ON r.scope=s.scope WHERE r.new_session=?',(session,)).fetchone()
    if row is None:raise ValueError('context_environment_binding_required')
    if row['bot_id']!=bot:raise ValueError('context_environment_bot_mismatch')
    return {k:row[k] for k in ('bot_id','scope_type','scope_id','adapter')}

def head(persona,templates,env):
    return '\n\n'.join(['第一部分：元任务与消息协议',templates['context_protocol'],'第二部分：核心人格',persona,'第三部分：服务端绑定环境',encode(env),templates['context_environment_notice']])

def preview(app,query,connection=None):
    from .control import identity
    from .storage import fingerprint
    from .persona import render
    def read(c):
        row=c.execute('SELECT * FROM scopes WHERE scope=?',(identity(query['bot_id'],query['scope_type'],query['scope_id']),)).fetchone()
        if not row:raise ValueError('scope_not_found')
        persona=c.execute('SELECT * FROM bot_personas WHERE bot_id=?',(row['bot_id'],)).fetchone()
        templates={r['name']:r['text'] for r in c.execute('SELECT name,max(revision),text FROM prompt_versions GROUP BY name')}
        text=head(render(json.loads(persona['value_json']),templates),templates,environment(c,row['session_id'],row['bot_id'],row))
        return dict(rendered=text,generation=row['generation'],preview=fingerprint([text,templates['context_extract_notice'],row['generation']]),notice='仅预览新epoch首部；确认重置取消本域未完成输入/任务，保留记忆与同版本旧日志。')
    if connection is not None:return read(connection)
    with app.db.transaction(read_only=True) as c:return read(c)
