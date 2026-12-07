"""Audit an explicit schema9/10/11 snapshot; output aggregates, never user content."""
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from DeepSeekRP.personaweaver.migrate import migrate, clean, EVIDENCE, EVENT_TABLES, ARCHIVE_ONLY


def verify(source):
    source=Path(source).resolve()
    def hashes():return {s:hashlib.sha256(Path(str(source)+s).read_bytes()).hexdigest() for s in ('','-wal','-shm') if Path(str(source)+s).exists()}
    before=hashes()
    if Path(str(source)+'-wal').exists() and Path(str(source)+'-wal').stat().st_size:raise ValueError('source_has_WAL_use_explicit_consistent_backup')
    with tempfile.TemporaryDirectory(prefix='pw-migration-audit-') as root:
        snapshot=Path(root)/'source.sqlite';destination=Path(root)/'schema12.sqlite'
        with sqlite3.connect(source.as_uri()+'?immutable=1',uri=True) as src,sqlite3.connect(snapshot) as dst:src.backup(dst)
        report=migrate(snapshot,destination);checked={}
        with sqlite3.connect(snapshot) as src,sqlite3.connect(destination) as dst:
            src.row_factory=dst.row_factory=sqlite3.Row
            tables={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            target_tables={r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            mapping={(r['source_kind'],r['bot_id'],r['scope_type'],r['scope_id'],r['source_id']):r['event_id'] for r in dst.execute('SELECT * FROM event_migration_map')}
            def target(kind,row,ident):return mapping.get((kind,row['bot_id'],row['scope_type'],row['scope_id'],ident),ident)
            def canonical(value):
                if isinstance(value,dict):return {k:canonical(json.loads(v)) if k.endswith('_json') and v is not None else canonical(v) for k,v in value.items()}
                if isinstance(value,list):return [canonical(x) for x in value]
                return value
            def compare(expected,actual):assert sorted((json.dumps(canonical(x),sort_keys=True) for x in expected))==sorted((json.dumps(canonical(x),sort_keys=True) for x in actual))
            expected_events=[dict(r) for r in src.execute('SELECT * FROM event_memories')] if report['source_schema']==11 else []
            for kind,table in EVENT_TABLES.items():
                if table not in tables:continue
                for row in src.execute(f'SELECT * FROM {table}'):
                    value=clean(dict(row));value['event_id']=target(kind,value,value['event_id']);value.setdefault('memory_status','active');expected_events.append(value)
            columns={r[1] for r in dst.execute('PRAGMA table_info(event_memories)')}
            compare([{k:v for k,v in x.items() if k in columns} for x in expected_events],[dict(r) for r in dst.execute('SELECT * FROM event_memories')]);checked['event_memories']=len(expected_events)
            for table in sorted(tables):
                if table in {*EVENT_TABLES.values(),'event_memories','schema_meta','sqlite_sequence','admin_sessions'}:continue
                records=[dict(r) for r in src.execute(f'SELECT * FROM "{table}"')]
                if report['source_schema']!=11 and (table in ARCHIVE_ONLY or table=='memory_operations'):
                    archived=[json.loads(r[0]) for r in dst.execute('SELECT payload_json FROM migration_archives WHERE table_name=? ORDER BY row_number',(f"schema{report['source_schema']}:{table}",))]
                    compare([clean(r) for r in records],archived);checked['archive:'+table]=len(records)
                if (report['source_schema']!=11 and table in ARCHIVE_ONLY) or table not in target_tables or table in ('migration_archives','epoch_blocks'):continue
                columns={r[1] for r in dst.execute(f'PRAGMA table_info("{table}")')};expected=[]
                for original in records:
                    value=clean(original)
                    if table=='event_versions':
                        value['event_id']=target(value['kind'],value,value['event_id']);value['kind']='event';payload=json.loads(value['snapshot_json'])
                        if isinstance(payload,dict):
                            if 'event_id' in payload:payload['event_id']=value['event_id']
                            if 'kind' in payload:payload['kind']='event'
                        value['snapshot_json']=json.dumps(payload)
                    if table=='scopes':value['enabled']=0
                    if table=='configuration_switches' and value['status']=='prepared':value['status']='cancelled'
                    if table=='recall_loads' and value['status']=='active':value['status']='superseded'
                    if table=='recall_batches' and value['status']=='planned':value['status']='cancelled'
                    if table=='send_batch_items' and value['status'] in ('pending','queued'):value['status']='unknown' if value['status']=='pending' else 'cancelled'
                    if table=='send_batches' and value['status']=='running':value['status']='interrupted'
                    if table=='inputs' and value['status'] in ('queued','running','uncertain'):value.update(status='failed',error='migration_manual_epoch_required')
                    if table=='jobs' and value['status'] not in ('complete','cancelled','unsupported'):value.update(status='cancelled',error='migration_manual_epoch_required')
                    if table=='obligations' and value['status']=='pending':value['status']='forbidden'
                    if table=='deliveries' and value['status']=='pending':value['status']='unknown'
                    if table=='retirement_operations' and value['status']!='complete':value.update(status='cancelled',error='migration_manual_epoch_required')
                    field={'memory_operations':'target_kind','memory_changes':'kind','deletion_markers':'kind'}.get(table)
                    if field and value[field] in EVENT_TABLES:
                        kind=value[field];idfield='target_id' if table=='memory_operations' else 'record_id';old=value[idfield];value[idfield]=target(kind,value,old);value[field]='event'
                        if table=='memory_operations':
                            for name in ('target_ids_json','new_ids_json'):value[name]=json.dumps([target(kind,value,x) for x in json.loads(value[name])])
                            try:result=json.loads(value['result'])
                            except ValueError:pass
                            else:
                                if isinstance(result,dict) and result.get('id')==old:result['id']=value[idfield]
                                value['result']=json.dumps(clean(result),ensure_ascii=False,separators=(',',':'),sort_keys=True)
                    expected.append({k:v for k,v in value.items() if k in columns})
                compare(expected,[dict(r) for r in dst.execute(f'SELECT * FROM "{table}"')]);checked[table]=len(records)
                assert not EVIDENCE.intersection(columns)
            assert not dst.execute('PRAGMA foreign_key_check').fetchall()
            assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert hashes()==before,'source_changed'
        return dict(source_schema=report['source_schema'],destination_schema=12,source_files_unchanged=True,all_preserved_columns_verified=True,
                    tables_checked=checked,event_id_mappings=len(report['event_id_mapping']),
                    note='Only specified ID/kind/source-removal/control-retirement transformations allowed; zero-row tables do not establish representative coverage.')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('source');args=parser.parse_args()
    print(json.dumps(verify(args.source),ensure_ascii=False,indent=2))
