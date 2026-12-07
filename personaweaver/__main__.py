"""python -m DeepSeekRP.personaweaver --data-dir PATH serve/init/admin/migrate。"""
import argparse
import getpass
import json
import logging
import secrets
import signal
import threading
from pathlib import Path
from .runtime import Application
from .migrate import migrate
from ..adapters.web.auth import password_hash
from ..infrastructure.persistence.admin_repository import AdminRepository


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--node', default='node')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init'); sub.add_parser('serve')
    admin = sub.add_parser('admin'); admin.add_argument('username'); admin.add_argument('master_account')
    migration = sub.add_parser('migrate'); migration.add_argument('source'); migration.add_argument('--prepare-test',action='store_true'); migration.add_argument('--adapter',choices=['napcat','olivos'],default='olivos')
    sub.add_parser('memory-check');sub.add_parser('verify-requests')
    upgrade=sub.add_parser('upgrade-v401');upgrade.add_argument('--apply-backup',help='显式执行；指定不存在的完整备份目录，默认仅预览')
    backup = sub.add_parser('snapshot'); backup.add_argument('destination')
    restore = sub.add_parser('restore'); restore.add_argument('source')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.command=='verify-requests':
        from .request_evidence import verify
        result=verify(args.data_dir);print(json.dumps(result));return
    if args.command=='upgrade-v401':
        from .upgrade_v401 import upgrade
        print(json.dumps(upgrade(args.data_dir,args.apply_backup),ensure_ascii=False));return
    if args.command in ('snapshot','restore'):
        from .release import snapshot,restore
        result=snapshot(args.data_dir,args.destination) if args.command=='snapshot' else restore(args.source,args.data_dir)
        print(json.dumps(result));return
    if args.command == 'memory-check':
        from .migration_test import check
        print(json.dumps(check(args.data_dir)));return
    if args.command == 'migrate' and args.prepare_test:
        from .migration_test import prepare
        print(json.dumps(prepare(args.source,args.data_dir,args.adapter)));return
    if args.command == 'migrate':
        result = migrate(args.source, Path(args.data_dir)/'memory.sqlite')
        logging.info('Migration complete: schema %s, %s tables', result['schema'], len(result['counts']))
        return
    application = Application(args.data_dir, args.node)
    try:
        if args.command == 'admin':
            password = getpass.getpass('Admin password: ')
            if len(password) < 12:
                raise ValueError('password_requires_12_characters')
            salt = secrets.token_hex(16)
            AdminRepository(application.db).save_account(args.username, password_hash(password, salt), salt, args.master_account)
            snapshot = application.config.snapshot()
            if args.master_account not in snapshot['value']['permissions']['master_accounts']:
                snapshot['value']['permissions']['master_accounts'].append(args.master_account)
                application.config.update(snapshot['value'], snapshot['revision'])
        elif args.command == 'serve':
            stop = threading.Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            application.start()
            logging.info('PersonaWeaver admin listening on loopback port %s', application.web.server_port)
            stop.wait()
    finally:
        application.close()


if __name__ == '__main__':
    main()
