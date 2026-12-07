"""无来源记忆仓储：短事务、作用域、CAS、操作幂等和变更 outbox。"""
from contextlib import nullcontext
import json
import uuid
from .storage import Conflict, encode, fingerprint, now
from .migrate import clean
from .memory_contract import CONTRACT, validate_value, check

KINDS = {'profile', 'knowledge', 'event'}


def scope_key(scope):
    value = tuple(scope)
    if len(value) != 3 or value[1] not in ('group', 'private') or any(not isinstance(x, str) or not x for x in value):
        raise ValueError('invalid_scope')
    return value


class MemoryRepository:
    def __init__(self, database):
        self.db = database

    def read(self, scope, kind, target):
        with self.db.transaction(read_only=True) as c:
            key = scope_key(scope)
            result = self._read(c, key, kind, target)
            marker = c.execute("SELECT generation FROM deletion_markers WHERE bot_id=? AND scope_type=? AND scope_id=? AND kind='scope' AND record_id='*'", key).fetchone()
            result['deletion_generation'] = marker[0] if marker else 0
            if kind == 'profile':
                marker = c.execute("SELECT generation FROM deletion_markers WHERE bot_id=? AND scope_type=? AND scope_id=? AND kind='profile' AND record_id=?", (*key,target)).fetchone()
                result['profile_generation'] = marker[0] if marker else 0
            return result

    def _read(self, c, scope, kind, target):
        if kind not in KINDS:
            raise ValueError('invalid_kind')
        where = 'bot_id=? AND scope_type=? AND scope_id=?'
        if kind in ('event',):
            table = 'event_memories'
            row = c.execute(f'SELECT * FROM {table} WHERE {where} AND event_id=?', (*scope, target)).fetchone()
            return dict(row) if row else {'revision': 0, 'event_id': target}
        profile = kind == 'profile'
        parent = 'person_profiles' if profile else 'knowledge_memories'
        table = 'profile_entries' if profile else 'knowledge_entries'
        args = (*scope, target) if profile else scope
        if profile:
            where += ' AND person_id=?'
        row = c.execute(f'SELECT * FROM {parent} WHERE {where}', args).fetchone()
        entries = [dict(r) for r in c.execute(f'SELECT * FROM {table} WHERE {where} ORDER BY created_at,entry_id', args)]
        legacy = c.execute('SELECT description FROM person_memories_long_term WHERE bot_id=? AND scope_type=? AND scope_id=? AND person_id=?', (*scope, target)).fetchone() if profile else None
        return {'legacy_description': legacy[0] if legacy else None, 'revision': row['revision'] if row else 0, 'entries': entries,
                'display_name': row['display_name'] if profile and row else ''}

    def list(self, scope, kind, limit=50, offset=0):
        if kind not in KINDS or not 1 <= limit <= 100 or offset < 0:
            raise ValueError('invalid_page')
        table, ident = {'profile': ('person_profiles', 'person_id'), 'knowledge': ('knowledge_entries', 'entry_id'),
                        'event': ('event_memories', 'event_id')}[kind]
        with self.db.transaction(read_only=True) as c:
            if kind == 'profile':
                return [dict(r) for r in c.execute('''SELECT person_id,display_name,revision,NULL AS legacy_description FROM person_profiles
                  WHERE bot_id=? AND scope_type=? AND scope_id=? UNION ALL
                  SELECT person_id,display_name,0 AS revision,description AS legacy_description FROM person_memories_long_term AS legacy
                  WHERE bot_id=? AND scope_type=? AND scope_id=? AND NOT EXISTS(
                    SELECT 1 FROM person_profiles p WHERE p.bot_id=legacy.bot_id AND p.scope_type=legacy.scope_type AND p.scope_id=legacy.scope_id AND p.person_id=legacy.person_id)
                  ORDER BY person_id LIMIT ? OFFSET ?''', (*scope_key(scope), *scope_key(scope), limit, offset))]
            return [dict(r) for r in c.execute(f'SELECT * FROM {table} WHERE bot_id=? AND scope_type=? AND scope_id=? ORDER BY {ident} LIMIT ? OFFSET ?', (*scope_key(scope), limit, offset))]

    def apply(self, scope, kind, target, expected_revision, value, operation_id, generation=0, profile_generation=0, _connection=None, _retire_existing=False):
        scope = scope_key(scope)
        check(CONTRACT['envelope']['properties']['id'],target,'id')
        check(CONTRACT['envelope']['properties']['expected_revision'],expected_revision,'expected_revision')
        if kind=='knowledge' and target!='scope':raise ValueError('knowledge_id_must_be_scope')
        if not _retire_existing:validate_value(kind,value)
        if kind not in KINDS or not isinstance(target, str) or not target or not operation_id:
            raise ValueError('invalid_target')
        if clean(value) != value:
            raise ValueError('evidence_fields_not_supported')
        digest = fingerprint([scope, kind, target, expected_revision, value, generation] + ([profile_generation] if profile_generation else []))
        stamp = now()
        with (nullcontext(_connection) if _connection is not None else self.db.transaction()) as c:
            if kind == 'profile':
                marker = c.execute("SELECT generation FROM deletion_markers WHERE bot_id=? AND scope_type=? AND scope_id=? AND kind='profile' AND record_id=?", (*scope,target)).fetchone()
                if profile_generation != (marker[0] if marker else 0): raise Conflict('deleted_profile_generation')
            prior = c.execute('SELECT * FROM control_operations WHERE operation_id=?', (operation_id,)).fetchone()
            if prior:
                if prior['fingerprint'] != digest:
                    raise Conflict('operation_id_conflict')
                return json.loads(prior['result_json'])
            marker = c.execute("SELECT generation FROM deletion_markers WHERE bot_id=? AND scope_type=? AND scope_id=? AND kind='scope' AND record_id='*'", scope).fetchone()
            if generation != (marker[0] if marker else 0):
                raise Conflict('deleted_generation')
            old = self._read(c, scope, kind, target)
            if _retire_existing:
                # Offline imports may contain legacy dates/lengths. Retirement preserves them exactly.
                if kind!='event' or not old['revision']:raise ValueError('missing_memory')
                preserved={k:old[k] for k in ('period_start','period_end','summary','extraction_status')}
                preserved.update(participants=json.loads(old['participants_json']),keywords=json.loads(old['keywords_json']),entries=json.loads(old['entries_json']),memory_status='deleted')
                if value!=preserved:raise ValueError('retirement_content_changed')
            if old['revision'] != expected_revision:
                raise Conflict('revision_conflict')
            revision = expected_revision + 1
            if kind in ('profile', 'knowledge'):
                self._entries(c, scope, kind, target, old, value, revision, stamp)
            else:
                self._event(c, scope, kind, target, value, revision, stamp, old)
            result = {'id': target, 'revision': revision, 'status': 'committed'}
            c.execute('INSERT INTO control_operations VALUES(?,?,?,?,?,?)',
                      (operation_id, encode(scope), 'memory', digest, encode(result), stamp))
            c.execute('INSERT INTO memory_changes(bot_id,scope_type,scope_id,kind,record_id,revision,operation_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
                      (*scope, kind, target, revision, operation_id, stamp))
            return result

    def _entries(self, c, scope, kind, target, old, value, revision, stamp):
        profile = kind == 'profile'
        if profile and value.get('clear_legacy'):
            c.execute('DELETE FROM person_memories_long_term WHERE bot_id=? AND scope_type=? AND scope_id=? AND person_id=?', (*scope,target))
        entries = value['entries']
        old_ids = {e['entry_id'] for e in old['entries']}
        ids, prepared = set(), []
        for entry in entries:
            item = dict(entry)
            ident = item.get('entry_id') or uuid.uuid4().hex
            if ident in ids:
                raise ValueError('duplicate_entry')
            ids.add(ident)
            status = item.get('status', 'active')
            current = item.get('in_current', True)
            keywords = item.get('keywords', [])
            prepared.append((ident, item, status, current, keywords))
        # 旧条目不能从历史消失，删除通过 revoked/归档表达。
        if not old_ids <= ids:
            raise ValueError('retain_history_as_revoked')
        table = 'profile_entries' if profile else 'knowledge_entries'
        where = 'bot_id=? AND scope_type=? AND scope_id=?'
        if profile:
            c.execute('INSERT INTO person_profiles VALUES(?,?,?,?,?,?,?) ON CONFLICT(bot_id,scope_type,scope_id,person_id) DO UPDATE SET display_name=excluded.display_name,revision=excluded.revision,updated_at=excluded.updated_at',
                      (*scope, target, value.get('display_name', old['display_name']), revision, stamp))
            c.execute(f'UPDATE {table} SET in_current=0 WHERE {where} AND person_id=?', (*scope, target))
        else:
            c.execute('INSERT INTO knowledge_memories VALUES(?,?,?,?,?) ON CONFLICT(bot_id,scope_type,scope_id) DO UPDATE SET revision=excluded.revision,updated_at=excluded.updated_at', (*scope, revision, stamp))
        for ident, item, status, current, keywords in prepared:
            existing = c.execute(f'SELECT * FROM {table} WHERE entry_id=?', (ident,)).fetchone()
            if existing and (tuple(existing[k] for k in ('bot_id', 'scope_type', 'scope_id')) != scope or (profile and existing['person_id'] != target)):
                raise Conflict('entry_scope_conflict')
            row = dict(zip(('bot_id', 'scope_type', 'scope_id'), scope), entry_id=ident,
                       category=item['category'], text=item['text'], basis=item['basis'], status=status,
                       created_at=existing['created_at'] if existing else stamp, updated_at=stamp)
            if profile:
                row.update(person_id=target, in_current=int(current))
            else:
                row['keywords_json'] = encode(keywords)
            columns = list(row)
            c.execute(f'INSERT INTO {table}({",".join(columns)}) VALUES({",".join("?" for _ in columns)}) ON CONFLICT(entry_id) DO UPDATE SET ' + ','.join(f'{k}=excluded.{k}' for k in columns if k != 'entry_id'), tuple(row.values()))
            c.execute('INSERT OR IGNORE INTO memory_index_jobs VALUES(?,?,?,?,?,?,?,?)',
                      (uuid.uuid4().hex, *scope, kind, ident, revision, 'queued'))

    def _event(self, c, scope, kind, target, value, revision, stamp, old):
        table = 'event_memories'
        row = dict(zip(('bot_id', 'scope_type', 'scope_id'), scope), event_id=target, revision=revision,
                   period_start=value['period_start'], period_end=value['period_end'],
                   participants_json=encode(value.get('participants', [])), keywords_json=encode(value.get('keywords', [])),
                   summary=value['summary'], entries_json=encode(value.get('entries', [])),
                   extraction_status=value.get('extraction_status', 'complete'), memory_status=value.get('memory_status', 'active'),
                   created_at=old.get('created_at', stamp), updated_at=stamp)
        other = c.execute(f'SELECT bot_id,scope_type,scope_id FROM {table} WHERE event_id=?', (target,)).fetchone()
        if other and tuple(other) != scope:
            raise Conflict('event_scope_conflict')
        columns = list(row)
        c.execute(f'INSERT INTO {table}({",".join(columns)}) VALUES({",".join("?" for _ in columns)}) ON CONFLICT(event_id) DO UPDATE SET ' + ','.join(f'{k}=excluded.{k}' for k in columns if k != 'event_id'), tuple(row.values()))
        c.execute('INSERT INTO event_versions VALUES(?,?,?,?,?,?,?,?)', (*scope, target, revision, kind, encode(row), stamp))
        c.execute('INSERT OR IGNORE INTO memory_index_jobs VALUES(?,?,?,?,?,?,?,?)', (uuid.uuid4().hex, *scope, kind, target, revision, 'queued'))
