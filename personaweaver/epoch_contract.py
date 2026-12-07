"""固定工具合同失败关闭；不自动改写旧 epoch 或重置上下文。"""
ERROR = 'tool_contract_changed_manual_epoch_required'


def blocked(app, session):
    with app.db.transaction(read_only=True) as c:
        return bool(c.execute('SELECT 1 FROM epoch_blocks WHERE session_id=?',(session,)).fetchone())


def record(app, session, error):
    if str(error) != ERROR:return False
    with app.db.transaction() as c:
        c.execute('INSERT OR REPLACE INTO epoch_blocks VALUES(?,?)',(session,ERROR))
    return True
