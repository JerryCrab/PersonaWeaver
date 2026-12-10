"""Source-free lexical retrieval and durable per-session load plans.

SQLite owns intent; dsh owns surface sequence numbers. Unacknowledged plans are
replayed by operation ID, never assumed rolled back after a flush failure.
"""
from contextlib import nullcontext
import json
import time
import uuid
from .storage import encode, fingerprint, Conflict
from .tokenizer import terms, NORMALIZER_VERSION

WHERE = 'bot_id=? AND scope_type=? AND scope_id=?'


def documents(c, scope):
    result = {}
    for kind in ('event',):
        for row in c.execute(f'SELECT * FROM event_memories WHERE {WHERE}', scope):
            value = dict(row)
            if value['memory_status'] != 'active':
                continue
            result[kind+':'+value['event_id']] = dict(kind=kind, id=value['event_id'], revision=value['revision'], content=value)
    parent = c.execute(f'SELECT revision FROM knowledge_memories WHERE {WHERE}', scope).fetchone()
    for row in c.execute(f'SELECT * FROM knowledge_entries WHERE {WHERE}', scope):
        value = dict(row)
        if value['status'] not in ('active', 'disputed'):
            continue
        # Scope revision is diagnostic; unrelated entry edits do not reload this entry.
        content = {k: value[k] for k in ('entry_id', 'category', 'text', 'basis', 'status', 'keywords_json')}
        result['knowledge:'+value['entry_id']] = dict(kind='knowledge', id=value['entry_id'], revision=parent[0] if parent else 0, content=content)
    for value in result.values():
        value['digest'] = fingerprint(value['content'])
    return result


def retrieve(c, scope, query, limit=8, time_range=None, kind=None, offset=0, visible=None):
    """Rebuildable scoped lexical index; reads current rows in the same snapshot."""
    docs = documents(c, scope)
    c.execute(f'DELETE FROM memory_index_terms WHERE {WHERE}', scope)
    scores = []
    query_terms = set(terms(query))
    for key, doc in docs.items():
        content = doc['content']
        fields = {'text': content.get('summary', content.get('text', '')), 'keywords': content.get('keywords_json', '')}
        indexed = {field: set(terms(text)) for field, text in fields.items()}
        for field, tokens in indexed.items():
            c.executemany('INSERT INTO memory_index_terms VALUES(?,?,?,?,?,?,?,?,?)',
                          [(*scope, token, doc['kind'], doc['id'], doc['revision'], field, NORMALIZER_VERSION) for token in tokens])
        if visible is not None and key not in visible:continue
        if kind is not None and doc['kind'] != kind:continue
        if time_range and doc['kind'] in ('event',):
            if content['period_end'] < time_range[0] or content['period_start'] > time_range[1]:
                continue
        score = sum(len(t)**2 * (3 if field == 'keywords' else 1) for field, tokens in indexed.items() for t in tokens & query_terms)
        if score:
            scores.append((score, key, doc))
    c.execute(f"UPDATE memory_index_jobs SET status='complete' WHERE {WHERE} AND status='queued'", scope)
    return [doc for _, _, doc in sorted(scores, key=lambda x: (-x[0], x[1]))[offset:offset+limit]]


class Recall:
    def __init__(self, app):
        self.app, self.db = app, app.db

    def cursor(self, c, scope):
        return c.execute(f'SELECT coalesce(max(seq),0) FROM memory_changes WHERE {WHERE}', scope).fetchone()[0]

    def plan(self, session, input_seq=0, data=None, metrics=None, timer=False):
        metrics = metrics or {}
        cfg = self.app.config.get()['recall']
        with self.db.transaction() as c:
            row = c.execute('SELECT * FROM scopes WHERE session_id=?', (session,)).fetchone()
            if not row:
                raise Conflict('stale_session')
            scope = tuple(row[k] for k in ('bot_id', 'scope_type', 'scope_id'))
            pending = c.execute("SELECT plan_json FROM recall_batches WHERE session_id=? AND status='planned' ORDER BY rowid LIMIT 1", (session,)).fetchone()
            if pending:
                return json.loads(pending[0])
            c.execute('INSERT OR IGNORE INTO recall_epochs(session_id,scope,epoch,generation) VALUES(?,?,?,?)', (session,row['scope'],row['epoch'],row['generation']))
            state = dict(c.execute('SELECT * FROM recall_epochs WHERE session_id=?', (session,)).fetchone())
            fresh = input_seq > state['last_input_seq']
            if fresh:
                state['wake_count'] += 1
                state['last_input_seq'] = input_seq
                state['query'] = (data or {}).get('text', '')
                person = (data or {}).get('sender_id')
                if person:
                    c.execute('INSERT OR IGNORE INTO recall_people VALUES(?,?)', (session, str(person)))
            due = (fresh and state['wake_count'] % cfg['every_messages'] == 0) or (timer and cfg['interval_seconds'] > 0 and time.time()-state['last_recall_time'] >= cfg['interval_seconds'])
            cursor = self.cursor(c, scope)
            all_docs = documents(c, scope)
            for person, in c.execute('SELECT person_id FROM recall_people WHERE session_id=?', (session,)):
                value = self.app.memory._read(c, scope, 'profile', person)
                value['entries'] = [e for e in value['entries'] if e['in_current'] and e['status'] in ('active', 'disputed')]
                if value['entries'] or value['legacy_description']:
                    all_docs['profile:'+person] = dict(kind='profile', id=person, revision=value['revision'], digest=fingerprint(value), content=value)
            from .context_payloads import project
            all_docs={key:project(doc) for key,doc in all_docs.items()}
            loaded = {r['memory_key']: dict(r) for r in c.execute("SELECT * FROM recall_loads WHERE session_id=? AND status='active'", (session,))}
            desired = {key: doc for key, doc in all_docs.items() if key in loaded or doc['kind'] == 'profile'}
            hits = retrieve(c, scope, state['query'], cfg['limit']) if due else []
            hits=[project(doc) for doc in hits]
            for doc in hits:
                desired[doc['kind']+':'+doc['id']] = doc
            nodes = metrics.get('nodes', [])
            distance = {int(n['seq']): sum(x['tokens'] for x in nodes[i+1:]) for i, n in enumerate(nodes)}
            hit_keys = {d['kind']+':'+d['id'] for d in hits}
            retire, add = [], []
            for key, old in loaded.items():
                new = desired.get(key)
                changed = not new or new['digest'] != old['digest']
                far = key in hit_keys and old['kind'] != 'profile' and (distance.get(old['surface_seq'], 0) >= cfg['distance_tokens'] or state['wake_count']-old['loaded_at_wake'] >= cfg['distance_messages'])
                if changed or far:
                    retire.append(dict(instance=old['instance'], target=old['surface_seq'], memory=old['memory_id'], reason='deleted' if not new else 'updated' if changed else 'distance'))
                else:
                    desired.pop(key, None)
            operation = uuid.uuid4().hex
            for key, doc in desired.items():
                add.append(dict(doc, key=key, instance=uuid.uuid4().hex))
            if due:
                state['recall_count'] += 1
                state['last_recall_time'] = time.time()
            plan = dict(instruction=self.app.prompts.freeze('recall:'+operation,c)['memory_change'], operation=operation, session=session, cursor=cursor, state=state, retire=retire, add=add, hits=list(hit_keys))
            c.execute('INSERT INTO recall_batches VALUES(?,?,?,?)', (operation, session, encode(plan), 'planned'))
            return plan

    def commit(self, plan, result):
        with self.db.transaction() as c:
            batch = c.execute('SELECT * FROM recall_batches WHERE operation_id=?', (plan['operation'],)).fetchone()
            if batch['status'] == 'complete':
                return
            if batch['status'] != 'planned' or not c.execute('SELECT 1 FROM scopes WHERE session_id=?',(plan['session'],)).fetchone():
                raise Conflict('retired_recall_plan')
            for item in plan['retire']:
                c.execute('UPDATE recall_loads SET status=? WHERE instance=?', ('deleted' if item['reason']=='deleted' else 'superseded', item['instance']))
            for item in plan['add']:
                c.execute('INSERT INTO recall_loads VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (item['instance'], plan['session'], item['key'], item['kind'], item['id'], item['revision'], item['digest'], result['nodes'][item['instance']], plan['state']['last_input_seq'], plan['state']['wake_count'], result.get('positions',{}).get(item['instance'],0), time.time(), 'active'))
            for key in plan['hits']:
                c.execute("UPDATE recall_loads SET last_recalled_at=? WHERE session_id=? AND memory_key=? AND status='active'", (time.time(), plan['session'], key))
            s = plan['state']
            c.execute('UPDATE recall_epochs SET cursor=?,wake_count=?,recall_count=?,last_input_seq=?,last_recall_time=?,query=? WHERE session_id=?', (plan['cursor'], s['wake_count'], s['recall_count'], s['last_input_seq'], s['last_recall_time'], s['query'], plan['session']))
            # The durable dsh log owns audit bodies. Drop duplicate SQLite plan
            # bodies after acknowledgement; incomplete plans alone need payloads.
            audit = {k: plan[k] for k in ('operation','session','cursor','retire')}
            audit['add'] = [{k:v for k,v in item.items() if k not in ('content','visible')} for item in plan['add']]
            c.execute("UPDATE recall_batches SET status='complete',plan_json=? WHERE operation_id=?", (encode(audit),plan['operation']))

    def check(self, session):
        with self.db.transaction(read_only=True) as c:
            row = c.execute('SELECT * FROM scopes WHERE session_id=?', (session,)).fetchone()
            state = c.execute('SELECT cursor FROM recall_epochs WHERE session_id=?', (session,)).fetchone()
            if not row or not state or state[0] != self.cursor(c, tuple(row[k] for k in ('bot_id','scope_type','scope_id'))):
                raise Conflict('memory_changed_reconcile_at_idle')
        return {'current': True}

    def synchronize(self, dsh, session, seq=0, data=None, timer=False):
        # A pending plan may precede this input. Replay it, then calculate a fresh
        # plan before allowing any model request. Continuous editing fails closed.
        for _ in range(8):
            metrics = dsh.request('context', session=session, metadata_only=True)
            plan = self.plan(session, seq, data, metrics.get('measurement'), timer)
            result = dsh.request('recall', session=session, plan=plan)
            if result.get('deferred'):
                if plan['state']['last_input_seq'] < seq:
                    # No system head means none of this plan was admitted. A
                    # later input may replace that abandoned first admission.
                    with self.db.transaction() as c:
                        c.execute("UPDATE recall_batches SET status='cancelled',plan_json='{}' WHERE operation_id=?", (plan['operation'],))
                    continue
                if timer:
                    raise Conflict('first_admission_waits_for_input')
                return
            self.commit(plan, result)
            try:
                self.check(session)
                if plan['state']['last_input_seq'] >= seq:
                    with self.db.transaction() as c:
                        c.execute('DELETE FROM recall_failures WHERE session_id=?', (session,))
                    return
            except Conflict:
                pass
        raise Conflict('recall_busy_retry_at_next_boundary')

    def observe(self, session, args, operation, _connection=None):
        with (nullcontext(_connection) if _connection is not None else self.db.transaction()) as c:
            if args['phase'] == 'start':
                fields = ('system_hash','tools_hash','message_hashes','estimated_tokens','media_count','media_bytes')
                value = {k: args[k] for k in fields}
                previous = c.execute('SELECT metadata_json FROM request_metrics WHERE session_id=? ORDER BY rowid DESC LIMIT 1', (session,)).fetchone()
                old = json.loads(previous[0]) if previous else {}
                prefix = 0
                if old.get('system_hash') == value['system_hash'] and old.get('tools_hash') == value['tools_hash']:
                    for a,b in zip(old.get('message_hashes',[]),value['message_hashes']):
                        if a != b: break
                        prefix += 1
                value['stable_prefix_messages'] = prefix
                value['prefix_unit'] = 'canonical_dsh_messages_not_provider_tokens'
                c.execute("INSERT INTO request_metrics VALUES(?,?,?,'running')", (operation,session,encode(value)))
            else:
                row = c.execute('SELECT metadata_json FROM request_metrics WHERE operation_id=? AND session_id=?', (operation,session)).fetchone()
                if not row: raise ValueError('unknown_request')
                value = json.loads(row[0]);value.update(elapsed_ms=args['elapsed_ms'],ttft_ms=args.get('ttft_ms'),usage=args.get('usage'))
                c.execute('UPDATE request_metrics SET metadata_json=?,status=? WHERE operation_id=?', (encode(value),'complete' if args['completed'] else 'uncertain',operation))
        return {'recorded':True}


def validate_read(args):
    if not isinstance(args,dict) or set(args)-{'kind','id','offset','query','limit'}:
        raise ValueError('invalid_read_parameters')
    kind=args.get('kind')
    if kind is not None and kind not in ('event','knowledge','profile'):raise ValueError('invalid_read_kind')
    offset=args.get('offset',0)
    if type(offset) is not int or not 0<=offset<=1000000:raise ValueError('invalid_read_offset')
    if 'query' in args:
        query=args['query']
        if 'id' in args or kind=='profile':raise ValueError('search_excludes_profile_and_id')
        if not isinstance(query,str) or not 1<=len(query.strip())<=2000:raise ValueError('invalid_search_query')
        limit=args.get('limit',8)
        if type(limit) is not int or not 1<=limit<=50:raise ValueError('invalid_search_limit')
    elif kind is None or 'limit' in args or ('id' in args and (not isinstance(args['id'],str) or not args['id'].strip() or len(args['id'])>200)):
        raise ValueError('invalid_read_parameters')


def search(c, scope, args, visible=None):
    validate_read(args)
    limit=args.get('limit',8);offset=args.get('offset',0)
    docs=retrieve(c,scope,args['query'].strip(),limit+1,kind=args.get('kind'),offset=offset,visible=visible)
    items=[];budget=12000
    for doc in docs[:limit]:
        content=doc['content'];text=content.get('summary',content.get('text',''))
        item=dict(kind=doc['kind'],id=doc['id'],summary=text[:400],truncated=len(text)>400)
        if doc['kind']=='event':item.update(period_start=content['period_start'],period_end=content['period_end'])
        else:item['category']=content['category']
        size=len(encode(item))
        if size>budget:break
        items.append(item);budget-=size
    more=len(docs)>len(items)
    return dict(memories=items,has_more=more,next_offset=offset+len(items) if more else None,matching='lexical',pagination='live')
