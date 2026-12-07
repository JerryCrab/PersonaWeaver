"""只读 schema 9/10/11 输入，输出 schema12 新库与独立原始备份；绝不就地升级。"""
import json
import os
import sqlite3
from pathlib import Path
from .storage import Database, encode

EVIDENCE = frozenset(('source_refs', 'source_refs_json', 'source_message_ids',
    'source_message_ids_json', 'source_event_refs', 'source_event_refs_json',
    'source_event_keys', 'source_event_keys_json', 'evidence_message_ids',
    'evidence_refs', 'source_observed_ids', 'source_ids'))


def clean(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key in EVIDENCE:
                continue
            if key.endswith('_json') and isinstance(item, str):
                result[key] = encode(clean(json.loads(item)))
            else:
                result[key] = clean(item)
        return result
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


# Only offline migration understands the retired two event categories.
EVENT_TABLES = {'short':'event_memories_short_term','long':'event_memories_long_term'}
ARCHIVE_ONLY = {'maintenance_jobs','memory_extraction_batches','memory_extraction_runs','memory_manual_requests',
    'recall_epochs','recall_people','recall_batches','recall_loads','recall_failures',
    'memory_index_jobs','memory_index_terms','control_operations',
    'extraction_tasks','extraction_stages','extraction_reads','extraction_commits','input_turn_boundaries','epoch_blocks'}


def migrate(source, destination):
    """只读9/10/11一致备份→新12库；冲突ID映射与旧控制状态显式退役。"""
    import uuid
    from collections import Counter
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or destination.exists():raise ValueError('new_destination_required')
    destination.parent.mkdir(parents=True, exist_ok=True)
    src=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True);src.row_factory=sqlite3.Row
    try:
        row=src.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
        version=int(row[0]) if row else 0
        if version not in (9,10,11):raise ValueError('schema_9_10_or_11_required')
        backup=destination.with_suffix(destination.suffix+f'.v{version}-backup')
        if backup.exists():raise ValueError('new_destination_required')
        with sqlite3.connect(backup) as saved:src.backup(saved)
        os.chmod(backup,0o600)
    finally:src.close()
    src=sqlite3.connect(backup.as_uri()+'?mode=ro',uri=True);src.row_factory=sqlite3.Row
    if version==11:
        try:
            with sqlite3.connect(destination) as target:
                src.backup(target)
                target.execute("UPDATE schema_meta SET value='12' WHERE key='schema_version'")
            db=Database(destination)
            with db.transaction() as c:
                c.execute('UPDATE scopes SET enabled=0')
                c.execute('DELETE FROM admin_sessions')
                c.execute("UPDATE configuration_switches SET status='cancelled' WHERE status='prepared'")
                c.execute("UPDATE inputs SET status='failed',error='migration_manual_epoch_required' WHERE status IN ('queued','running','uncertain')")
                c.execute("UPDATE jobs SET status='cancelled',error='migration_manual_epoch_required' WHERE status NOT IN ('complete','cancelled','unsupported')")
                c.execute("UPDATE obligations SET status='forbidden' WHERE status='pending'")
                c.execute("UPDATE deliveries SET status='unknown' WHERE status='pending'")
                c.execute("UPDATE send_batch_items SET status='unknown' WHERE status='pending'")
                c.execute("UPDATE send_batch_items SET status='cancelled' WHERE status='queued'")
                c.execute("UPDATE send_batches SET status='interrupted' WHERE status='running'")
                c.execute("UPDATE retirement_operations SET status='cancelled',error='migration_manual_epoch_required' WHERE status!='complete'")
                c.execute("UPDATE recall_loads SET status='superseded' WHERE status='active'")
                c.execute("UPDATE recall_batches SET status='cancelled' WHERE status='planned'")
                c.execute("INSERT OR REPLACE INTO epoch_blocks SELECT session_id,'tool_contract_changed_manual_epoch_required' FROM scopes")
                if c.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('migration_foreign_key_check_failed')
                if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('migration_integrity_failed')
            return {'schema':12,'source_schema':11,'backup':str(backup),'manual_new_session_required':True,'event_id_mapping':[], 'counts':{r[0]:src.execute('SELECT count(*) FROM '+r[0]).fetchone()[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}}
        except BaseException:
            for suffix in ('','-wal','-shm'):Path(str(destination)+suffix).unlink(missing_ok=True)
            raise
        finally:src.close()
    tables={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    rows=lambda table:[dict(r) for r in src.execute(f'SELECT * FROM "{table}"')] if table in tables else []
    current=[(kind,row) for kind,table in EVENT_TABLES.items() for row in rows(table)]
    versions=rows('event_versions')
    key=lambda kind,row:(kind,row['bot_id'],row['scope_type'],row['scope_id'],row['event_id'])
    keys={key(kind,row) for kind,row in current}|{key(row['kind'],row) for row in versions}
    if any(k[0] not in EVENT_TABLES for k in keys):
        src.close();raise ValueError('unsupported_legacy_event_kind')
    # Deleted-only identities and operation references also need a collision-safe mapping.
    for table,kind_field,id_field in (('memory_changes','kind','record_id'),('deletion_markers','kind','record_id'),('memory_operations','target_kind','target_id')):
        for row in rows(table):
            if row[kind_field] not in EVENT_TABLES:continue
            prefix=(row[kind_field],row['bot_id'],row['scope_type'],row['scope_id'])
            keys.add((*prefix,row[id_field]))
            if table=='memory_operations':
                for field in ('target_ids_json','new_ids_json'):
                    keys.update((*prefix,ident) for ident in json.loads(row[field]))
    counts_by_id=Counter(k[-1] for k in keys);used={k[-1] for k in keys};mapping={}
    for k in sorted(keys):
        target=k[-1]
        if counts_by_id[target]>1:
            target='migrated-event-'+uuid.uuid5(uuid.NAMESPACE_URL,encode(k)).hex
            while target in used:target+='-m'
        used.add(target);mapping[k]=target
    counts={}
    try:
        db=Database(destination)
        with db.transaction() as c:
            c.execute('PRAGMA defer_foreign_keys=ON')
            target_tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            def insert(table,data):
                columns=[r[1] for r in c.execute(f'PRAGMA table_info("{table}")') if r[1] in data]
                c.execute(f'INSERT INTO "{table}"({",".join(columns)}) VALUES({",".join("?" for _ in columns)})',tuple(data[k] for k in columns))
            for k,target in mapping.items():
                c.execute('INSERT INTO event_migration_map VALUES(?,?,?,?,?,?,?,?)',(version,*k,target,'id_collision' if counts_by_id[k[-1]]>1 else 'identity'))
            for kind,row in current:
                value=clean(row);value['event_id']=mapping[key(kind,row)];insert('event_memories',value)
            counts['event_memories']=len(current)
            for row in versions:
                value=clean(row);target=mapping[key(row['kind'],row)];snapshot=json.loads(value['snapshot_json'])
                if isinstance(snapshot,dict):
                    if 'event_id' in snapshot:snapshot['event_id']=target
                    if 'kind' in snapshot:snapshot['kind']='event'
                value.update(event_id=target,kind='event',snapshot_json=encode(snapshot));insert('event_versions',value)
            counts['event_versions']=len(versions)
            for table in sorted(tables):
                if table in {*EVENT_TABLES.values(),'event_versions','schema_meta','sqlite_sequence','admin_sessions'}:continue
                records=rows(table)
                if table in ARCHIVE_ONLY or table=='memory_operations':
                    for number,row in enumerate(records):
                        c.execute('INSERT INTO migration_archives VALUES(?,?,?)',('schema'+str(version)+':'+table,number,encode(clean(row))))
                    counts['archive:'+table]=len(records)
                if table in ARCHIVE_ONLY or table not in target_tables:continue
                for row in records:
                    data=clean(row)
                    if table=='scopes':data['enabled']=0
                    if table=='configuration_switches' and data['status']=='prepared':data['status']='cancelled'
                    if table=='inputs' and data['status'] in ('queued','running','uncertain'):
                        data.update(status='failed',error='migration_manual_epoch_required')
                    if table=='jobs' and data['status'] not in ('complete','cancelled','unsupported'):
                        data.update(status='cancelled',error='migration_manual_epoch_required')
                    if table=='obligations' and data['status']=='pending':data['status']='forbidden'
                    if table=='deliveries' and data['status']=='pending':data['status']='unknown'
                    if table=='retirement_operations' and data['status']!='complete':data.update(status='cancelled',error='migration_manual_epoch_required')
                    kind_field={'memory_changes':'kind','memory_operations':'target_kind','deletion_markers':'kind'}.get(table)
                    if kind_field and data[kind_field] in EVENT_TABLES:
                        old_kind=data[kind_field];id_field='record_id' if table!='memory_operations' else 'target_id'
                        old_id=data[id_field];lookup=(old_kind,data['bot_id'],data['scope_type'],data['scope_id'],old_id)
                        data[kind_field]='event';data[id_field]=mapping.get(lookup,old_id)
                        if table=='memory_operations':
                            for field in ('target_ids_json','new_ids_json'):
                                data[field]=encode([mapping.get((*lookup[:-1],ident),ident) for ident in json.loads(data[field])])
                            try:result=json.loads(data['result'])
                            except (ValueError,TypeError):pass  # Legacy textual outcomes are preserved verbatim.
                            else:
                                if isinstance(result,dict) and result.get('id')==old_id:result['id']=data[id_field]
                                data['result']=encode(clean(result))
                    insert(table,data)
                counts[table]=len(records)
            for row in c.execute('SELECT session_id FROM scopes').fetchall():
                c.execute('INSERT OR REPLACE INTO epoch_blocks VALUES(?,?)',(row[0],'tool_contract_changed_manual_epoch_required'))
            if c.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('migration_foreign_key_check_failed')
            if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('migration_integrity_failed')
        return {'schema':12,'source_schema':version,'counts':counts,'backup':str(backup),
                'event_id_mapping':[dict(source_kind=k[0],scope=list(k[1:4]),source_id=k[-1],event_id=v) for k,v in sorted(mapping.items())],
                'manual_new_session_required':True,'legacy_profiles':counts.get('person_memories_long_term',0)}
    except BaseException:
        for suffix in ('','-wal','-shm'):Path(str(destination)+suffix).unlink(missing_ok=True)
        raise
    finally:src.close()
