"""停机整目录副本/恢复；不覆盖现有目录，不把单库回滚当成整套回滚。"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil


def hashes(root):
    result={}
    for p in sorted(root.rglob('*')):
        if p.is_symlink():raise ValueError('snapshot_symlink_denied')
        if p.is_file() and p.name not in ('writer.lock','snapshot-manifest.json'):
            result[str(p.relative_to(root))]=hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def combination():
    root=Path(__file__).resolve().parents[1]
    result={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ('agent_runtime/product-lock.json','agent_runtime/runtime-lock.json')}
    files={}
    for folder in ('personaweaver','adapters','infrastructure'):
        for path in sorted((root/folder).rglob('*')):
            if path.is_file() and path.suffix in ('.py','.json','.sql','.js','.html','.css') and '__pycache__' not in path.parts:
                files[str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
    result['core']=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    return result


def snapshot(source,target):
    source,target=Path(source).resolve(),Path(target).resolve()
    if not source.is_dir() or target.exists() or source in target.parents:raise ValueError('new_external_destination_required')
    with open(source/'writer.lock','a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ValueError('stop_service_before_snapshot') from None
        before=hashes(source)
        shutil.copytree(source,target,ignore=shutil.ignore_patterns('writer.lock','snapshot-manifest.json'))
        os.chmod(target,0o700)
        if hashes(target)!=before:raise ValueError('snapshot_verification_failed')
        (target/'snapshot-manifest.json').write_text(json.dumps(dict(format=1,combination=combination(),files=before),indent=2)+'\n')
    return dict(status='verified',files=len(before),combination=combination())


def restore(source,target):
    source,target=Path(source).resolve(),Path(target).resolve()
    if target.exists() or source in target.parents:raise ValueError('new_external_destination_required')
    manifest=json.loads((source/'snapshot-manifest.json').read_text())
    if manifest['format']!=1 or manifest['files']!=hashes(source):raise ValueError('snapshot_integrity_failed')
    if manifest['combination']!=combination():raise ValueError('restore_matching_release_required')
    shutil.copytree(source,target,ignore=shutil.ignore_patterns('snapshot-manifest.json','writer.lock'))
    os.chmod(target,0o700)
    if hashes(target)!=manifest['files']:raise ValueError('restore_verification_failed')
    return dict(status='restored',files=len(manifest['files']),notice='使用匹配本体/薄桥/dsh组合；保持平台停机，核查接纳开关后启动')
