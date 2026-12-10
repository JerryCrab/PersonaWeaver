"""独立管理服务；不构造伪聊天，不调用旧 CommandService。"""
import copy
import json
import tempfile
import uuid
from .config import validate
from .storage import Conflict, encode, now, fingerprint
from .control import ControlRepository
from .storage import Database


class AdminService:
    def __init__(self, application):
        self.app = application

    def audit(self, actor, action):
        with self.app.db.transaction() as c:
            c.execute('INSERT INTO admin_actions VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (uuid.uuid4().hex, actor['username'], 'web', '', 'group', '', action, '{}', 'complete', now()))

    def status(self, actor, query=None):
        data = self.app.control.status()
        for item in data['scopes']:item['revision']=fingerprint(item)
        with self.app.db.transaction(read_only=True) as c:
            data['pressure']=[dict(r) for r in c.execute('SELECT * FROM scope_pressure')]
            data['rotations']=[dict(r) for r in c.execute('SELECT job_id,scope,old_session,new_session,status,error FROM rotations ORDER BY rowid DESC LIMIT 100')]
            data['epoch_blocks']=[dict(r) for r in c.execute('SELECT s.scope,s.session_id,b.error FROM scopes s JOIN epoch_blocks b ON b.session_id=s.session_id')]
        from .config_switch import pending
        record = pending(self.app)
        from .media_status import status as media_status
        data['media']=media_status(self.app)
        data['configuration_switch'] = {'operation_id': record['operation_id'], 'status': record['status']} if record else None
        data['connection_application']=self.app.connection_application
        data['enabled'] = self.app.config.get()['enabled']
        data['napcat'] = self.app.napcat.stats if self.app.napcat else {'online': False}
        data['bridge'] = {'bots': list(self.app.host.connections) if self.app.host else []}
        data['dsh'] = {'running': bool(self.app.dsh and self.app.dsh.process.poll() is None)}
        return data

    def config(self, actor):
        from .settings import fields
        return dict(self.app.config.snapshot(),fields=fields(),effective_web={**self.app.web.config,'auth':self.app.config.get()['web']['auth']} if self.app.web else None,connection_state=self.status(actor),model_validation=self.app.model_validation)

    def save_config(self, actor, value, revision):
        from .config_switch import require_settled
        with self.app.state_lock:
            require_settled(self.app)
            return self._save_config(actor, value, revision)

    def _save_config(self, actor, value, revision):
        old = self.app.config.get()
        validate(value)
        if old['napcat']['bot_id'] and value['napcat']['bot_id']!=old['napcat']['bot_id']:
            raise Conflict('bot_change_requires_overview')
        # 已有绑定必须使用显式人工切换；普通保存不能暗中重置上下文。
        if value['model'] != old['model']:
            with self.app.db.transaction(read_only=True) as c:
                if self.app.dsh or c.execute('SELECT 1 FROM scopes LIMIT 1').fetchone():
                    raise Conflict('explicit_manual_configuration_switch_required')
        if any(value[k]!=old[k] for k in ('rotation','execution','media','transport')):
            from .config_switch import require_idle
            require_idle(self.app)
        result = self.app.config.update(value, revision)
        self.app.control.capacity=value['rotation']['queue_capacity']
        result['application']={'saved':True,'web_restart_required':value['web']!=old['web'],'connection_validation':'not_checked'}
        if any(value[k]!=old[k] for k in ('rotation','execution','media','transport')) and self.app.dsh:
            self.app.dsh.close();self.app.dsh=None;self.app.opened.clear()
        if value['model']!=old['model']:self.app.model_validation={'status':'not_checked'}
        if value['napcat'] != old['napcat'] or value['bridge'] != old['bridge'] or value['transport']!=old['transport']:
            try:self.app.apply_connections()
            except Exception:result['application']['connection_error']='platform_configuration_apply_failed'
        result['application']['connections']=self.app.connection_application
        self.app.refresh_host_policy()
        self.audit(actor, 'configuration')
        return result

    def control(self, actor, body):
        from .config_switch import require_settled, finish, switch
        with self.app.state_lock:
            if body['action'] == 'resume_config_switch':
                result = finish(self.app)
                self.audit(actor, 'resume_config_switch')
                return result
            require_settled(self.app)
            if body['action'] == 'switch_configuration':
                result = switch(self.app, body)
                self.audit(actor, 'switch_configuration')
                return result
            return self._control(actor, body)

    def _control(self, actor, body):
        action = body['action']
        if action=='retry_media_cleanup':
            from .config_switch import require_idle
            require_idle(self.app)
            self.app.collect_media()
            self.audit(actor,action)
            return self.status(actor)
        if action=='recover_media':
            from .config_switch import require_idle
            require_idle(self.app)
            row=self.app.control.scope(body['scope'])
            dsh=self.app._ensure_dsh()
            if row['session_id'] not in self.app.opened:
                dsh.request('open',session=row['session_id'],resume=True);self.app.opened.add(row['session_id'])
            result=dsh.request('media_recover',session=row['session_id'],seq=body['input_seq'])
            self.audit(actor,action)
            return result
        if action in ('start', 'pause'):
            snapshot = self.app.config.snapshot()
            snapshot['value']['enabled'] = action == 'start'
            self.app.config.update(snapshot['value'], snapshot['revision'])
        elif action == 'scope':
            from .overview import writable
            writable(self.app,body['bot_id'],body['scope_type'],body['scope_id'])
            self.app.control.configure_scope(body['bot_id'], body['scope_type'], body['scope_id'],
                                             body['adapter'], body['enabled'], body['silent'], expected=body.get('revision'))
        elif action == 'retire_memory':
            return self.app.queue_retirement(body['scope'], body['operation_id'], body['target_seq'], body['memory_id'])
        elif action == 'cancel_retirement':
            return self.app.cancel_retirement(body['operation_id'])
        elif action == 'clear_context':
            from .overview import writable
            writable(self.app,body['bot_id'],body['scope_type'],body['scope_id'])
            from .admin_memory import maintain
            result = maintain(self.app, body)
            self.audit(actor, action)
            return result
        elif action == 'retry_rotation':
            return self.app.rotations.retry(body['job_id'])
        elif action == 'reconnect':
            self.app.apply_connections()
        else:
            raise ValueError('unsupported_control')
        self.app.refresh_host_policy()
        self.audit(actor, action)
        return self.status(actor)

    def test(self, actor, body):
        # 隔离库与确定性发送器不持有 Application 的生产 adapter。
        with tempfile.TemporaryDirectory(prefix='pw-admin-test-') as root:
            control = ControlRepository(Database(root + '/test.sqlite'))
            scope = control.configure_scope('test-bot', 'group', 'test-group', 'test', True, bool(body.get('silent', False)))
            message = {'bot_id': 'test-bot', 'scope_type': 'group', 'scope_id': 'test-group',
                       'sender_id': 'test-person', 'message_id': 'test-input', 'segments': [],
                       'text': str(body.get('text', 'synthetic'))[:2000], 'mentions': ['test-bot']}
            first = control.accept(message, 'test')
            duplicate = control.accept(message, 'test')
            effects = []
            try:
                record, fresh = control.prepare_delivery(scope['session_id'], 'test-send', {'text': 'synthetic result', 'responding_to_ids': ['test-input']})
                if fresh:
                    effects.append('simulated')
                    control.settle_delivery('test-send', {'status': 'confirmed', 'message_id': 'simulated-1'})
            except PermissionError:
                pass
            result = {'isolated': True, 'duplicate_input_deduped': first['seq'] == duplicate['seq'],
                      'simulated_sends': len(effects), 'status': control.status()}
        self.audit(actor, 'isolated_test')
        return result

    def memories(self, actor, query):
        scope = (query['bot_id'], query['scope_type'], query['scope_id'])
        if query.get('export') == '1':
            from .admin_memory import export_scope
            return export_scope(self.app, scope)
        if query.get('history') == '1':
            if query['kind'] not in ('event',):
                raise ValueError('event_history_only')
            with self.app.db.transaction(read_only=True) as c:
                return {'items': [dict(r) for r in c.execute('SELECT revision,kind,snapshot_json,created_at FROM event_versions WHERE bot_id=? AND scope_type=? AND scope_id=? AND event_id=? AND kind=? ORDER BY revision DESC LIMIT 100 OFFSET ?', (*scope, query['id'], query['kind'], int(query.get('offset', 0))))]}
        if query.get('id'):
            return self.app.memory.read(scope, query['kind'], query['id'])
        return {'items': self.app.memory.list(scope, query['kind'], offset=int(query.get('offset', 0)))}
