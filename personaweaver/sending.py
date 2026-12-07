"""批量先完整校验，再按位置单项执行；重复调用只读持久回执。"""
import json
import uuid
from .storage import Conflict,encode,fingerprint


def validate_message(args):
    if not isinstance(args,dict) or set(args)-{'text','reply_to_message_id','responding_to_ids'}:raise ValueError('invalid_send_fields')
    if not isinstance(args.get('text'),str) or not 1<=len(args['text'].strip())<=2000 or len(args['text'])>2000:raise ValueError('invalid_send_text')
    if 'reply_to_message_id' in args and (not isinstance(args['reply_to_message_id'],str) or not 1<=len(args['reply_to_message_id'])<=200):raise ValueError('invalid_reply_id')
    ids=args.get('responding_to_ids',[])
    if not isinstance(ids,list) or len(ids)>50 or any(not isinstance(x,str) or not 1<=len(x)<=200 for x in ids) or len(set(ids))!=len(ids):raise ValueError('invalid_reply_associations')


def messages(args):
    if isinstance(args,dict) and 'messages' in args:
        if set(args)!={'messages'} or not isinstance(args['messages'],list) or not 1<=len(args['messages'])<=5:raise ValueError('invalid_send_batch')
        for item in args['messages']:validate_message(item)
        return args['messages']
    validate_message(args)
    return None


def result(app,operation):
    with app.db.transaction(read_only=True) as c:
        batch=c.execute('SELECT * FROM send_batches WHERE operation_id=?',(operation,)).fetchone()
        items=[]
        for row in c.execute('SELECT * FROM send_batch_items WHERE batch_id=? ORDER BY position',(operation,)):
            receipt=c.execute('SELECT result_json FROM delivery_receipts WHERE operation_id=?',(row['operation_id'],)).fetchone()
            items.append(dict(position=row['position'],delivery_id=row['operation_id'],**(json.loads(receipt[0]) if receipt else {'status':row['status']})))
    statuses=[x['status'] for x in items]
    status='in_progress' if batch['status']=='running' else 'confirmed' if all(s=='confirmed' for s in statuses) else 'unknown' if 'unknown' in statuses else 'partial' if 'confirmed' in statuses else 'failed'
    return {'batch_id':operation,'status':status,'all_confirmed':status=='confirmed','items':items}


def send(app,session,args,operation):
    parts=messages(args)
    if parts is None:return app._send_one(session,args,operation)
    digest=fingerprint(args)
    with app.db.transaction() as c:
        if c.execute('SELECT 1 FROM deliveries WHERE operation_id=?',(operation,)).fetchone():raise Conflict('send_operation_shape_conflict')
        old=c.execute('SELECT * FROM send_batches WHERE operation_id=?',(operation,)).fetchone()
        if old:
            if old['session_id']!=session or old['fingerprint']!=digest:raise Conflict('batch_operation_conflict')
        else:
            c.execute('INSERT INTO send_batches VALUES(?,?,?,?)',(operation,session,digest,'running'))
            for i,item in enumerate(parts):
                ident='send-item-'+uuid.uuid5(uuid.NAMESPACE_URL,encode([operation,i])).hex
                c.execute('INSERT INTO send_batch_items VALUES(?,?,?,?,?)',(operation,i,ident,encode(item),'queued'))
    if old:return result(app,operation)
    try:
        for i,item in enumerate(parts):
            with app.db.transaction() as c:
                row=c.execute('SELECT * FROM send_batch_items WHERE batch_id=? AND position=?',(operation,i)).fetchone()
                c.execute("UPDATE send_batch_items SET status='pending' WHERE batch_id=? AND position=?",(operation,i))
            try:receipt=app._send_one(session,item,row['operation_id'])
            except (ValueError,PermissionError):receipt={'status':'cancelled'}
            except Exception:receipt={'status':'unknown'}
            # Host acceptance only permits continuing distinct OlivOS items; it is never platform confirmed.
            with app.db.transaction() as c:
                c.execute('INSERT OR REPLACE INTO delivery_receipts VALUES(?,?)',(row['operation_id'],encode({k:v for k,v in receipt.items() if k!='delivery_id'})))
                c.execute('UPDATE send_batch_items SET status=? WHERE batch_id=? AND position=?',(receipt['status'],operation,i))
            if receipt['status']!='confirmed' and not (receipt['status']=='unknown' and receipt.get('host_accepted') is True):break
    finally:
        with app.db.transaction() as c:
            c.execute("UPDATE send_batch_items SET status='cancelled' WHERE batch_id=? AND status='queued'",(operation,))
            c.execute("UPDATE send_batches SET status='settled' WHERE operation_id=?",(operation,))
    return result(app,operation)
