"""Read-only media observability. Never starts/resumes a model session."""
import json

def status(app):
    try:
        value=json.loads((app.root/'dsh'/'media-v402'/'journal.json').read_text())
    except FileNotFoundError:return {'version':1,'sessions':[],'cache_bytes':0}
    result=[]
    for session,item in value['sessions'].items():
        result.append(dict(session_id=session,released=item['released'],pending_read_seq=item.get('pending_read_seq'),batches=[dict(input_seq=b['seq'],status=b['status'],error=b.get('error',''),image_ids=[i['id'] for i in b['images']]) for b in item['batches'].values()]))
    with app.db.transaction(read_only=True) as c:cleanup=[dict(r) for r in c.execute('SELECT * FROM media_cleanup')]
    return dict(version=1,sessions=result,cache_bytes=sum(i['bytes'] for i in value['owned'].values()),cleanup=cleanup)
