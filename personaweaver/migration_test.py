"""旧记忆本机联调入口：新目录、一致副本、无网络、只输出计数。"""
import fcntl
import os
from pathlib import Path
from .config import ConfigService
from .control import ControlRepository
from .storage import Database
from .migrate import migrate
from .memory import MemoryRepository
from .recall import documents, retrieve
from .tokenizer import terms

MEMORY_TABLES=('event_memories','event_versions','person_profiles','profile_entries','person_memories_long_term','knowledge_memories','knowledge_entries')


def prepare(source, root, adapter):
    root=Path(root).resolve()
    if root.exists():raise ValueError('new_data_directory_required_do_not_overwrite_e2e')
    if adapter not in ('napcat','olivos'):raise ValueError('invalid_adapter')
    root.mkdir(parents=True,mode=0o700)
    result=migrate(source,root/'memory.sqlite')
    db=Database(root/'memory.sqlite');control=ControlRepository(db)
    with db.transaction() as c:
        c.execute('DELETE FROM admin_sessions');c.execute('DELETE FROM admin_accounts')
        # 旧库通常没有 v4 scopes；由记忆归属建禁用的新会话，不复制旧人格文件或配置。
        scopes=set()
        for table in MEMORY_TABLES:
            scopes.update(tuple(r) for r in c.execute(f'SELECT DISTINCT bot_id,scope_type,scope_id FROM {table}'))
        for bot,kind,ident in sorted(scopes):control.configure_scope(bot,kind,ident,adapter,False,True,connection=c)
        c.execute('UPDATE scopes SET enabled=0,silent=1')
    cfg=ConfigService(root/'config.json');value=cfg.snapshot()
    bots={s[0] for s in scopes}
    if len(bots)==1:value['value']['napcat']['bot_id']=next(iter(bots))
    cfg.update(value['value'],value['revision'])
    report=check(root)
    return dict(source_schema=result['source_schema'],schema=12,disabled=True,old_accounts_removed=True,**report)


def check(root):
    root=Path(root).resolve()
    if not (root/'memory.sqlite').is_file():raise ValueError('existing_database_required')
    with open(root/'writer.lock','a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ValueError('stop_service_before_memory_check') from None
        db=Database(root/'memory.sqlite');memory=MemoryRepository(db)
        with db.transaction() as c:
            counts={table:c.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in MEMORY_TABLES}
            scopes=[tuple(r) for r in c.execute('SELECT bot_id,scope_type,scope_id FROM scopes')]
            visible=hits=profiles=0
            for scope in scopes:
                docs=documents(c,scope);visible+=len(docs)
                # 使用真实记忆内部关键词，绝不输出查询词、ID、正文或结果。
                for kind in ('event','knowledge'):
                    sample=next((v for v in docs.values() if v['kind']==kind and terms(v['content'].get('summary',v['content'].get('text','')))),None)
                    if sample:
                        query=sample['content'].get('summary',sample['content'].get('text',''))
                        found=retrieve(c,scope,query,limit=50)
                        if not found:raise ValueError('migrated_memory_not_retrievable')
                        if any(tuple(d['content'].get(k,scope[i]) for i,k in enumerate(('bot_id','scope_type','scope_id')))!=scope for d in found):raise ValueError('recall_scope_mismatch')
                        hits+=1
                for row in c.execute('SELECT person_id FROM person_profiles WHERE bot_id=? AND scope_type=? AND scope_id=?',scope).fetchall():
                    value=memory._read(c,scope,'profile',row[0])
                    if value['entries'] or value['legacy_description']:profiles+=1
            if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or c.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('migration_integrity_failed')
        return dict(counts=counts,configured_scopes=len(scopes),retrievable_documents=visible,lexical_queries_with_hits=hits,visible_profiles=profiles,network_requests=0)
