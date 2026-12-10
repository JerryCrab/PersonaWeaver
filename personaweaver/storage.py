"""现行 schema 12；在线入口拒绝旧库，升级只能显式离线执行。"""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 12


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


class Conflict(ValueError):
    pass


class Database:
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as c:
            tables = c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if tables:
                row = c.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
                if not row or int(row[0]) != SCHEMA_VERSION:
                    raise ValueError('offline_schema_12_migration_required')
            else:
                # complete_statement 保留触发器中的分号，DDL 与版本号同一事务提交。
                statement = ''
                for line in Path(__file__).with_name('schema.sql').read_text().splitlines(True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        c.execute(statement)
                        statement = ''
                c.execute('INSERT INTO schema_meta VALUES(?,?)', ('schema_version', str(SCHEMA_VERSION)))
            # Additive administration tables for current schema12 databases.
            for statement in Path(__file__).with_name('administration.sql').read_text().split(';'):
                if statement.strip(): c.execute(statement)
            if not c.execute("SELECT 1 FROM schema_meta WHERE key='v402_feature_version'").fetchone():
                for name in ('profile_capacity_insert','profile_capacity_update'):
                    c.execute('DROP TRIGGER IF EXISTS '+name)
                schema=Path(__file__).with_name('schema.sql').read_text()
                start=schema.index('CREATE TRIGGER profile_capacity_insert')
                stop=schema.index('CREATE UNIQUE INDEX idx_profile_preferred_address',start)
                statement=''
                for line in schema[start:stop].splitlines(True):
                    statement+=line
                    if sqlite3.complete_statement(statement):c.execute(statement);statement=''
                c.execute("INSERT INTO schema_meta VALUES('v402_feature_version','1')")
            # 用建表前的状态界定 P4；建表、旧模板快照和迁移标记必须一起提交。
            from .persona_history import migrate
            migrate(c)
            from .prompts import initialize
            initialize(c, legacy=bool(tables) and 'prompt_versions' not in {r[0] for r in tables})
        os.chmod(self.path, 0o600)

    @contextmanager
    def transaction(self, read_only=False):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('PRAGMA journal_mode=WAL')
            if read_only:
                c.execute('PRAGMA query_only=ON')
            c.execute('BEGIN' if read_only else 'BEGIN IMMEDIATE')
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def schema_version(self):
        return SCHEMA_VERSION
