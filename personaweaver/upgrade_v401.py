"""测试期显式停机清理运行状态；先整目录备份，保留记忆/配置/人格/Prompt。"""
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
from .storage import Database
from .config import ConfigService
RUNTIME=('memory_write_attempts','card_draws','media_cleanup','observed_messages','media_assets','input_continuations','input_turn_boundaries','extraction_reads','extraction_commits','extraction_stages','extraction_tasks','jobs','obligations','delivery_associations','delivery_receipts','send_batch_items','send_batches','deliveries','inputs','retirement_operations','control_operations','runtime_diagnostics','recall_loads','recall_batches','recall_people','recall_failures','recall_epochs','request_metrics','epoch_blocks','conversation_summaries','rotations','scope_pressure','epoch_personas','context_contracts','prompt_bindings','model_requests','observation_events','observation_surfaces','admin_sessions')
def upgrade(root,backup=None):
    root=Path(root).resolve()
    with sqlite3.connect(f'file:{root / "memory.sqlite"}?mode=ro',uri=True) as c:
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in RUNTIME if t in tables}
        if 'configuration_switches' in tables and c.execute("SELECT 1 FROM configuration_switches WHERE status='prepared'").fetchone():raise ValueError('finish_pending_configuration_before_upgrade')
    if not backup:return dict(mode='preview',clear_counts=counts,clear_directories=['dsh','requests'],retain='记忆及索引、配置、作用域目录、账号、人格、Prompt版本；新epoch全部禁用静默')
    backup=Path(backup).resolve()
    if backup.exists() or root in backup.parents:raise ValueError('new_external_backup_required')
    with open(root/'writer.lock','a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ValueError('stop_service_before_upgrade') from None
        shutil.copytree(root,backup,ignore=shutil.ignore_patterns('writer.lock'));os.chmod(backup,0o700)
        # 一致SQLite副本覆盖复制时的db；停机锁内无本体写入。
        with sqlite3.connect(root/'memory.sqlite') as src,sqlite3.connect(backup/'memory.sqlite') as dest:src.backup(dest)
        config=ConfigService(root/'config.json');snapshot=config.snapshot();value=snapshot['value'];value['enabled']=False;value['napcat']['enabled']=False;value['bridge']['enabled']=False;config.update(value,snapshot['revision'])
        db=Database(root/'memory.sqlite')
        from .config_switch import reset_scope
        with db.transaction() as c:
            from .evolution import finish
            for row in c.execute("SELECT job_id FROM persona_evolutions WHERE status IN ('pending','running')").fetchall():finish(c,row[0],'interrupted')
            for table in RUNTIME:c.execute('DELETE FROM '+table)
            for row in c.execute('SELECT scope FROM scopes').fetchall():reset_scope(c,row[0],'v401_explicit_upgrade')
            c.execute('UPDATE scopes SET enabled=0,silent=1')
        for folder in ('dsh','requests'):
            if (root/folder).exists():shutil.rmtree(root/folder)
    return dict(mode='complete',backup=str(backup),cleared_counts=counts,notice='启动后核查总览，再显式启用测试作用域和平台；不复用旧会话。回退须停机恢复整个备份目录和旧源码组合。')
