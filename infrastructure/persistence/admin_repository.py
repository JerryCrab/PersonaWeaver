"""管理认证仓储，不向查询层暴露认证秘密。"""
import os
from ...personaweaver.storage import now as now_iso


class AdminRepository:
    def __init__(self,database):self.db=database;os.chmod(database.path,0o600)
    def account(self,username):
        with self.db.transaction() as c:
            row=c.execute('SELECT * FROM admin_accounts WHERE username=?',(username,)).fetchone()
        return dict(row) if row else None
    def save_account(self,username,password_hash,salt,master):
        with self.db.transaction() as c:
            c.execute('INSERT INTO admin_accounts VALUES(?,?,?,?,1,1,?) ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash,salt=excluded.salt,master_account=excluded.master_account,enabled=1,password_revision=password_revision+1',(username,password_hash,salt,master,now_iso()))
            c.execute('DELETE FROM admin_sessions WHERE username=?',(username,))
    def create_session(self,token_hash,username,csrf_hash,now,expires,revision):
        with self.db.transaction() as c:
            c.execute('DELETE FROM admin_sessions WHERE expires_at<?',(now,))
            c.execute('INSERT INTO admin_sessions VALUES(?,?,?,?,?,?,?)',(token_hash,username,csrf_hash,now,now,expires,revision))
    def session(self,token_hash):
        with self.db.transaction() as c:
            row=c.execute('SELECT * FROM admin_sessions WHERE token_hash=?',(token_hash,)).fetchone()
        return dict(row) if row else None
    def touch(self,token_hash,now):
        with self.db.transaction() as c:c.execute('UPDATE admin_sessions SET last_seen_at=? WHERE token_hash=?',(now,token_hash))
    def logout(self,token_hash):
        with self.db.transaction() as c:c.execute('DELETE FROM admin_sessions WHERE token_hash=?',(token_hash,))
    def valid_admin_exists(self,masters):
        with self.db.transaction() as c:
            return any(row[0] in masters for row in c.execute('SELECT master_account FROM admin_accounts WHERE enabled=1'))
