"""持久输入与发送账本；网络调用永不处于 SQLite 事务内。"""
from contextlib import nullcontext
import json
import uuid
from .storage import Conflict, encode, fingerprint, now


def identity(bot, scope_type, scope_id, platform='qq'):
    if platform != 'qq' or scope_type not in ('group', 'private') or not str(bot) or not str(scope_id):
        raise ValueError('invalid_identity')
    return encode([platform, str(bot), scope_type, str(scope_id)])


_UNSET=object()


class ControlRepository:
    def __init__(self, database, capacity=1000):
        self.db, self.capacity = database, capacity

    def configure_scope(self, bot, scope_type, scope_id, adapter, enabled=False, silent=False, expected=_UNSET, connection=None):
        key = identity(bot, scope_type, scope_id)
        if adapter not in ('napcat', 'olivos', 'test') or type(enabled) is not bool or type(silent) is not bool:
            raise ValueError('invalid_scope_configuration')
        with (self.db.transaction() if connection is None else nullcontext(connection)) as c:
            from .persona import Personas
            Personas(self.db).initialize(str(bot),c)
            old = c.execute('SELECT * FROM scopes WHERE scope=?', (key,)).fetchone()
            if expected is not _UNSET and expected!=(fingerprint(dict(old)) if old else None):raise Conflict('scope_configuration_conflict')
            if old and old['adapter'] != adapter:
                if c.execute("SELECT 1 FROM deliveries WHERE scope=? AND status='pending'", (key,)).fetchone() or c.execute("SELECT 1 FROM inputs WHERE scope=? AND status='running'", (key,)).fetchone():
                    raise Conflict('adapter_busy')
            c.execute('INSERT INTO scopes(scope,bot_id,platform,scope_type,scope_id,session_id,adapter,enabled,silent) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET adapter=excluded.adapter,enabled=excluded.enabled,silent=excluded.silent',
                      (key, str(bot), 'qq', scope_type, str(scope_id), 'pw-' + uuid.uuid4().hex, adapter, int(enabled), int(silent)))
            current=c.execute('SELECT session_id FROM scopes WHERE scope=?',(key,)).fetchone()
            Personas(self.db).freeze(current[0],str(bot),c)
            if silent:
                c.execute("UPDATE obligations SET status='forbidden' WHERE scope=? AND status='pending'", (key,))
        return dict(c.execute('SELECT * FROM scopes WHERE scope=?',(key,)).fetchone()) if connection is not None else self.scope(key)

    def scope(self, key):
        with self.db.transaction(read_only=True) as c:
            row = c.execute('SELECT * FROM scopes WHERE scope=?', (key,)).fetchone()
            if not row:
                raise PermissionError('scope_not_configured')
            return dict(row)

    def _preflight(self, c, message, adapter):
        key = identity(message['bot_id'], message['scope_type'], message['scope_id'])
        if str(message['sender_id']) == str(message['bot_id']):
            return None, {'status': 'ignored_self'}
        scope = c.execute('SELECT * FROM scopes WHERE scope=?', (key,)).fetchone()
        if not scope or not scope['enabled'] or scope['adapter'] != adapter:
            raise PermissionError('ingress_not_authorized')
        prior = c.execute('SELECT seq,status FROM inputs WHERE scope=? AND message_id=?', (key, message['message_id'])).fetchone()
        if prior:
            return scope, dict(prior)
        if c.execute("SELECT count(*) FROM inputs WHERE scope=? AND status IN ('queued','running')", (key,)).fetchone()[0] >= self.capacity:
            raise Conflict('input_capacity')
        return scope, None

    def preflight(self, message, adapter):
        # 无媒体/网络；真正接纳的写事务内再次执行同一授权及去重检查。
        with self.db.transaction(read_only=True) as c:
            return self._preflight(c, message, adapter)[1]

    def accept(self, message, adapter):
        with self.db.transaction() as c:
            scope, result = self._preflight(c, message, adapter)
            if result is not None:
                return result
            key = scope['scope']
            policy = 'forbid' if scope['silent'] else ('require' if str(message['bot_id']) in message.get('mentions', []) else 'auto')
            message = dict(message)
            if message.get('reply_to'):
                referenced = c.execute('SELECT platform_message_id,sender_id,sender_name,plain_text FROM observed_messages WHERE bot_id=? AND scope_type=? AND scope_id=? AND platform_message_id=?',
                                       (scope['bot_id'], scope['scope_type'], scope['scope_id'], message['reply_to'])).fetchone()
                message['reply_snapshot'] = dict(referenced) if referenced else {'status': 'unavailable', 'message_id': message['reply_to']}
            cursor = c.execute('INSERT INTO inputs(scope,message_id,payload,policy,status,created_at) VALUES(?,?,?,?,?,?)',
                               (key, message['message_id'], encode(message), policy, 'queued', now()))
            if policy == 'require':
                c.execute("INSERT INTO obligations(scope,message_id,status) VALUES(?,?,'pending')", (key, message['message_id']))
            # 同一事务记录观察消息，平台 ID/引用属于运行合同，不是记忆证据。
            c.execute('INSERT OR IGNORE INTO observed_messages(bot_id,scope_type,scope_id,platform_message_id,sender_id,sender_name,segments_json,mentioned_user_ids_json,reply_to_message_id,plain_text,source,is_self,received_at,observed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (scope['bot_id'], scope['scope_type'], scope['scope_id'], message['message_id'], str(message['sender_id']), message.get('sender_name', ''), encode(message['segments']), encode(message.get('mentions', [])), message.get('reply_to'), message.get('text', ''), adapter, 0, message.get('timestamp', now()), now()))
            return {'seq': cursor.lastrowid, 'status': 'queued'}

    def claim(self, key):
        with self.db.transaction() as c:
            scope = c.execute('SELECT enabled FROM scopes WHERE scope=?', (key,)).fetchone()
            if c.execute("SELECT 1 FROM scope_pressure WHERE scope=? AND status='blocked'",(key,)).fetchone():return None
            if c.execute("SELECT 1 FROM rotations WHERE scope=? AND status IN ('ready','preparing','failed')",(key,)).fetchone():return None
            if not scope or not scope[0]:
                return None
            row = c.execute("SELECT * FROM inputs WHERE scope=? AND status='queued' ORDER BY seq LIMIT 1", (key,)).fetchone()
            if not row:
                return None
            c.execute("UPDATE inputs SET status='running' WHERE seq=?", (row['seq'],))
            return dict(row)

    def finish(self, seq, status, error=''):
        if status not in ('complete', 'uncertain', 'failed'):
            raise ValueError('invalid_input_status')
        with self.db.transaction() as c:
            c.execute('UPDATE inputs SET status=?,error=? WHERE seq=?', (status, error, seq))

    def recover(self):
        # 不确定模型接纳不能直接重放，否则重复工具可能使用新的 call ID。
        with self.db.transaction() as c:
            c.execute("""UPDATE obligations SET status='unknown' WHERE status='pending' AND (
                EXISTS(SELECT 1 FROM inputs i WHERE i.scope=obligations.scope AND i.message_id=obligations.message_id AND i.status='running')
                OR EXISTS(SELECT 1 FROM deliveries d JOIN delivery_associations a ON a.operation_id=d.operation_id WHERE d.scope=obligations.scope AND a.message_id=obligations.message_id AND d.status='pending'))""")
            c.execute("UPDATE inputs SET status='uncertain',error='process_interrupted' WHERE status='running'")
            c.execute("INSERT OR REPLACE INTO delivery_receipts SELECT operation_id,'{\"status\":\"unknown\"}' FROM deliveries WHERE status='pending'")
            c.execute("UPDATE deliveries SET status='unknown' WHERE status='pending'")
            c.execute("UPDATE send_batch_items SET status='unknown' WHERE status='pending'")
            c.execute("UPDATE send_batch_items SET status='cancelled' WHERE status='queued'")
            c.execute("UPDATE send_batches SET status='interrupted' WHERE status='running'")
            c.execute("UPDATE retirement_operations SET status='uncertain' WHERE status='running'")

    def prepare_delivery(self, session, operation, args, memory_guard=False):
        from .sending import validate_message
        validate_message(args)
        digest = fingerprint(args)
        with self.db.transaction() as c:
            if c.execute('SELECT 1 FROM send_batches WHERE operation_id=?',(operation,)).fetchone():raise Conflict('send_operation_shape_conflict')
            scope = c.execute('SELECT * FROM scopes WHERE session_id=?', (session,)).fetchone()
            if not scope or not scope['enabled'] or scope['silent']:
                raise PermissionError('send_forbidden')
            if c.execute("SELECT 1 FROM inputs WHERE scope=? AND status='running' AND policy='forbid'", (scope['scope'],)).fetchone():
                raise PermissionError('turn_forbidden')
            previous = c.execute('SELECT * FROM deliveries WHERE operation_id=?', (operation,)).fetchone()
            if previous:
                if previous['session_id'] != session or previous['fingerprint'] != digest:
                    raise Conflict('delivery_operation_conflict')
                return dict(previous), False
            if memory_guard:
                cursor = c.execute('SELECT cursor FROM recall_epochs WHERE session_id=?',(session,)).fetchone()
                latest = c.execute('SELECT coalesce(max(seq),0) FROM memory_changes WHERE bot_id=? AND scope_type=? AND scope_id=?',tuple(scope[k] for k in ('bot_id','scope_type','scope_id'))).fetchone()[0]
                if not cursor or cursor[0] != latest:
                    raise Conflict('memory_changed_reconcile_at_idle')
            c.execute('INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?,?)',
                      (operation, scope['scope'], session, scope['generation'], digest, encode(args), 'pending', None, now()))
            related=args.get('responding_to_ids')
            if not related:
                related=[r[0] for r in c.execute("SELECT message_id FROM inputs WHERE scope=? AND status='running'",(scope['scope'],))]
            for message in related:
                # Persist explicit association, or only this scope's current executing input. Never queued inputs.
                if c.execute('SELECT 1 FROM inputs WHERE scope=? AND message_id=?',(scope['scope'],message)).fetchone():
                    c.execute('INSERT OR IGNORE INTO delivery_associations VALUES(?,?)',(operation,message))
            return dict(scope), True

    def settle_delivery(self, operation, result):
        status = result.get('status')
        if status not in ('confirmed', 'failed', 'unknown'):
            status = 'unknown'
        if status == 'confirmed' and not result.get('message_id'):
            status = 'unknown'
        with self.db.transaction() as c:
            row = c.execute('SELECT * FROM deliveries WHERE operation_id=?', (operation,)).fetchone()
            c.execute('UPDATE deliveries SET status=?,platform_message_id=? WHERE operation_id=?', (status, result.get('message_id'), operation))
            receipt={'status':status,'message_id':result.get('message_id')}
            if 'host_accepted' in result:receipt['host_accepted']=result['host_accepted'] is True
            c.execute('INSERT OR REPLACE INTO delivery_receipts VALUES(?,?)',(operation,encode(receipt)))
            current=c.execute('SELECT session_id,generation FROM scopes WHERE scope=?',(row['scope'],)).fetchone()
            if current and tuple(current)==(row['session_id'],row['generation']) and status in ('confirmed','unknown'):
                for associated in c.execute('SELECT message_id FROM delivery_associations WHERE operation_id=?',(operation,)):
                    c.execute("UPDATE obligations SET status=? WHERE scope=? AND message_id=? AND status='pending'",(status,row['scope'],associated[0]))
        return dict(receipt,delivery_id=operation)

    def status(self):
        with self.db.transaction(read_only=True) as c:
            return {table: [dict(r) for r in c.execute(f'SELECT * FROM {table} ORDER BY rowid DESC LIMIT 100')]
                    for table in ('scopes', 'inputs', 'obligations', 'deliveries', 'jobs', 'retirement_operations','send_batches','send_batch_items','delivery_receipts')}
