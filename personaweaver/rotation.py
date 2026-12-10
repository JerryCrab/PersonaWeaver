"""持久轮换意图；短接纳屏障与 generation CAS，跨 dsh flush 不假设原子性。"""
import json
import time
import uuid
from .storage import Conflict, encode, fingerprint, now
from .recall import documents
from .budgets import target, reserve, hard as hard_limit

class Rotations:
    def __init__(self,app):self.app,self.db=app,app.db

    def trigger(self,session):
        with self.db.transaction(read_only=True) as c:
            row=c.execute('SELECT * FROM rotations WHERE old_session=? AND status NOT IN (\'complete\',\'cancelled\')',(session,)).fetchone()
            if row:return row['job_id']
        operation='rotation:'+session
        self.app.jobs.request(session,{'kind':'all','instruction':self.app.prompts.current('rotation_request')},operation,manual=True,rotation=True)
        return operation

    def pressure(self,row,metrics,incoming=None):
        cfg=self.app.config.get();limits=cfg['rotation'];incoming=incoming or {}
        # 正文按字符保守预估；图片1024是官方计量上界而非精确值，最终完整请求另在产品wire检查。
        text=len(encode({k:v for k,v in incoming.items() if k!='segments'}))+sum(len(encode(s)) for s in incoming.get('segments',[]) if s.get('type')!='image')
        media=[s for s in incoming.get('segments',[]) if s.get('type')=='image']
        extra=sum(len(s.get('inline',''))*3//4 for s in media)
        tokens=metrics['measurement']['totalTokens']+text+len(media)*1024+reserve(cfg)
        count=metrics['media']['count']+len(media);size=metrics['media']['bytes']+extra
        single_input_too_large=(text+len(media)*1024+reserve(cfg)>hard_limit(cfg) or len(media)>limits['media_count'] or extra>limits['media_bytes'])
        incoming_bytes=2*len(encode({k:v for k,v in incoming.items() if k!='segments'}).encode())+sum(len(encode(s).encode())*2 if s.get('type')!='image' else len(s.get('inline','')) for s in incoming.get('segments',[]))
        request_bytes=metrics.get('estimated_request_bytes',65536)+incoming_bytes
        single_input_too_large=single_input_too_large or incoming_bytes+65536>cfg['media']['request_body_bytes']
        hard=tokens>hard_limit(cfg) or count>limits['media_count'] or size>limits['media_bytes'] or request_bytes>cfg['media']['request_body_bytes']
        soft=tokens>target(cfg)*limits['soft_percent']/100 or count>limits['media_count']*.6 or size>limits['media_bytes']*.6 or request_bytes>cfg['media']['request_body_bytes']*.75
        reason='model_request_body_estimate_exceeded' if request_bytes>cfg['media']['request_body_bytes'] else 'context_image_budget_exceeded' if count>limits['media_count'] or size>limits['media_bytes'] else 'hard_watermark'
        with self.db.transaction() as c:
            c.execute('INSERT INTO scope_pressure VALUES(?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET status=excluded.status,metrics_json=excluded.metrics_json,reason=excluded.reason,updated_at=excluded.updated_at',(row['scope'],'blocked' if hard else 'soft' if soft else 'normal',encode(dict(tokens=tokens,media_count=count,media_bytes=size,estimated_request_bytes=request_bytes)),reason if hard else '',now()))
        baseline_soft=(metrics['measurement']['totalTokens']+reserve(cfg)>target(cfg)*limits['soft_percent']/100 or metrics['media']['count']>limits['media_count']*.6 or metrics['media']['bytes']>limits['media_bytes']*.6 or metrics.get('estimated_request_bytes',65536)>cfg['media']['request_body_bytes']*.75)
        defer_media=len(media)>cfg['media']['describe_threshold'] and not baseline_soft and not hard
        if soft and not single_input_too_large and not defer_media:
            try:self.trigger(row['session_id'])
            except ValueError:pass # 尚无完整会话时单条超限明确失败，不能制造空快照任务。
        return 'single_input_too_large' if single_input_too_large else 'hard_watermark' if hard else None

    def _loads(self,c,row,job):
        key=tuple(row[k] for k in ('bot_id','scope_type','scope_id'));docs=documents(c,key)
        keys={r[0] for r in c.execute("SELECT memory_key FROM recall_loads WHERE session_id=? AND status='active'",(row['session_id'],))}
        for person, in c.execute('SELECT person_id FROM recall_people WHERE session_id=?',(row['session_id'],)):
            value=self.app.memory._read(c,key,'profile',person)
            value['entries']=[e for e in value['entries'] if e['in_current'] and e['status'] in ('active','disputed')]
            if value['entries'] or value['legacy_description']:
                ident='profile:'+person;keys.add(ident)
                docs[ident]=dict(kind='profile',id=person,revision=value['revision'],content=value,digest=fingerprint(value))
        loads=[]
        for key in sorted(keys&docs.keys()):
            from .context_payloads import project
            value=project(docs[key]);loads.append(dict(value,key=key,instance=job+':'+fingerprint([key,value['digest']])[:24]))
        return loads

    def run(self,job_id):
        try:return self._run(job_id)
        except Exception as error:
            # 包括 ensure/open 和计划初始化失败；禁止preparing永久被调度重试。
            with self.db.transaction() as c:
                c.execute("UPDATE rotations SET status='failed',error=? WHERE job_id=? AND status IN ('ready','preparing')",(str(error)[:120],job_id))
            raise

    def _run(self,job_id):
        with self.db.transaction() as c:
            task=c.execute('SELECT * FROM rotations WHERE job_id=?',(job_id,)).fetchone()
            if not task or task['status'] not in ('ready','preparing'):return
            row=c.execute('SELECT * FROM scopes WHERE scope=?',(task['scope'],)).fetchone()
            if row['session_id']==task['new_session']:
                c.execute("UPDATE rotations SET status='complete' WHERE job_id=?",(job_id,));return
            if (row['session_id'],row['generation'],row['epoch'])!=(task['old_session'],task['old_generation'],task['old_epoch']):
                c.execute("UPDATE rotations SET status='cancelled',error='stale_rotation' WHERE job_id=?",(job_id,));return
            if c.execute("SELECT 1 FROM inputs WHERE scope=? AND status='running'",(row['scope'],)).fetchone() or c.execute("SELECT 1 FROM deliveries WHERE scope=? AND status='pending'",(row['scope'],)).fetchone():return
            c.execute("UPDATE rotations SET status='preparing' WHERE job_id=?",(job_id,))
            summary=c.execute('SELECT * FROM conversation_summaries WHERE job_id=?',(job_id,)).fetchone()
            if not summary:raise Conflict('rotation_requires_saved_summary')
            evolution=c.execute('SELECT status FROM persona_evolutions WHERE job_id=?',(job_id,)).fetchone()
            from .evolution import TERMINAL
            if evolution and evolution[0] not in TERMINAL:raise Conflict('rotation_requires_evolution_terminal')
            self.app.personas.freeze(task['new_session'],row['bot_id'],c,environment=row)
        dsh=self.app._ensure_dsh()
        try:
            if task['old_session'] not in self.app.opened:
                dsh.request('open',session=task['old_session'],resume=True);self.app.opened.add(task['old_session'])
            plan=json.loads(task['seed_json']) if task['seed_json'] else None
            if not plan:
                tail=dsh.request('rotation_tail',session=task['old_session'],cursor=summary['cursor'])
                with self.db.transaction() as c:
                    cursor=self.app.recall.cursor(c,tuple(row[k] for k in ('bot_id','scope_type','scope_id')))
                    cfg=self.app.config.get();limits=cfg['rotation']
                    plan=dict(tail,job_id=job_id,source_session=task['old_session'],source_epoch=task['old_epoch'],source_cursor=summary['cursor'],summary=summary['content'],loads=self._loads(c,row,job_id),memory_cursor=cursor,
                              output_reserve=reserve(cfg),token_limit=hard_limit(cfg),
                              media_count=limits['media_count'],media_bytes=limits['media_bytes'],request_body_bytes=cfg['media']['request_body_bytes'])
                    c.execute('UPDATE rotations SET seed_json=?,end_cursor=? WHERE job_id=?',(encode(plan),tail['end'],job_id))
            if task['new_session'] not in self.app.opened:
                exists=any(task['new_session'] in str(p) for p in (self.app.root/'dsh'/'sessions').rglob('*'))
                dsh.request('open',session=task['new_session'],resume=exists);self.app.opened.add(task['new_session'])
            installed=dsh.request('install_seed',session=task['new_session'],plan=plan)
            dsh.request('verify_seed',session=task['new_session'])
            with self.db.transaction() as c:
                key=tuple(row[k] for k in ('bot_id','scope_type','scope_id'))
                if self.app.recall.cursor(c,key)!=plan['memory_cursor']:raise Conflict('rotation_memory_changed')
                changed=c.execute('UPDATE scopes SET session_id=?,epoch=epoch+1,generation=generation+1 WHERE scope=? AND session_id=? AND epoch=? AND generation=?',(task['new_session'],row['scope'],task['old_session'],task['old_epoch'],task['old_generation'])).rowcount
                if not changed:raise Conflict('rotation_generation_conflict')
                c.execute('INSERT INTO recall_epochs(session_id,scope,epoch,generation,cursor) VALUES(?,?,?,?,?)',(task['new_session'],row['scope'],row['epoch']+1,row['generation']+1,plan['memory_cursor']))
                for load in plan['loads']:
                    c.execute('INSERT INTO recall_loads VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(load['instance'],task['new_session'],load['key'],load['kind'],load['id'],load['revision'],load['digest'],installed['nodes'][load['instance']],0,0,0,time.time(),'active'))
                c.execute('INSERT INTO recall_people SELECT ?,person_id FROM recall_people WHERE session_id=?',(task['new_session'],task['old_session']))
                c.execute("UPDATE jobs SET status='cancelled',error='epoch_rotated' WHERE session_id=? AND status IN ('queued','running','failed','interrupted')",(task['old_session'],))
                c.execute("UPDATE recall_batches SET status='cancelled',plan_json='{}' WHERE session_id=? AND status='planned'",(task['old_session'],))
                c.execute("UPDATE recall_loads SET status='superseded' WHERE session_id=? AND status='active'",(task['old_session'],))
                c.execute("UPDATE rotations SET status='complete',error='' WHERE job_id=?",(job_id,))
                c.execute('DELETE FROM scope_pressure WHERE scope=?',(row['scope'],))
                c.execute("INSERT OR IGNORE INTO media_cleanup VALUES(?,'pending','')",(task['old_session'],))
            self.app.collect_media()
        except Exception as error:
            # 不回滚 dsh 写入。保留候选/seed，显式重试先查询持久 checkpoint。
            with self.db.transaction() as c:
                c.execute("UPDATE rotations SET status='failed',error=? WHERE job_id=?",(str(error)[:120],job_id))
            raise

    def retry(self,job_id):
        with self.db.transaction() as c:
            task=c.execute('SELECT * FROM rotations WHERE job_id=?',(job_id,)).fetchone()
            if not task or task['status']!='failed':raise Conflict('rotation_not_retryable')
            row=c.execute('SELECT * FROM scopes WHERE scope=?',(task['scope'],)).fetchone()
            if row['session_id']!=task['old_session'] or row['generation']!=task['old_generation']:raise Conflict('stale_rotation')
            # 失败候选绝不直接用于 CAS；从固定 S/E、当前依赖重建新的候选。
            c.execute("INSERT OR IGNORE INTO media_cleanup VALUES(?,'pending','')",(task['new_session'],))
            candidate='pw-'+uuid.uuid4().hex
            self.app.personas.freeze(candidate,row['bot_id'],c,environment=row)
            c.execute("UPDATE rotations SET status='ready',new_session=?,seed_json=NULL,error='' WHERE job_id=?",(candidate,job_id))
        return {'status':'ready','job_id':job_id}
