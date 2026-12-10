"""持久提取任务。写权限、读取版本与提交回执在 SQLite 同一短事务内确认。"""
import json
import uuid
from .storage import Conflict, encode, fingerprint, now
from .job_prompts import prompt
from .memory_contract import WRITE_TOOLS, normalize_write
from .write_errors import WriteDenied
from .epoch_contract import ERROR, blocked, record
from .budgets import ERROR_CODES

TERMINAL = ("complete", "failed", "interrupted", "cancelled")


class Jobs:
    def __init__(self, app):
        self.app, self.db = app, app.db
        with self.db.transaction() as c:
            from .evolution import finish
            for r in c.execute("SELECT job_id FROM persona_evolutions WHERE status IN ('pending','running')").fetchall():finish(c,r[0],'interrupted')
            c.execute(
                "UPDATE jobs SET status='interrupted',error='process_interrupted_retry_required' "
                "WHERE status='running'"
            )

    def _bound(self, c, job, enabled=True):
        row = c.execute(
            "SELECT * FROM scopes WHERE scope=?", (job["scope"],)
        ).fetchone()
        if (
            not row
            or (enabled and not row["enabled"])
            or (row["session_id"], row["generation"])
            != (job["session_id"], job["generation"])
        ):
            raise PermissionError("stale_job_binding")
        return row

    def request(self, session, args, operation, manual=False, rotation=False):
        kind = args.get("kind")
        if kind not in (
            ("all", "person", "knowledge") if manual else ("person", "knowledge")
        ):
            raise ValueError("invalid_job_kind")
        if (
            not isinstance(args.get("instruction"), str)
            or not 1 <= len(args["instruction"]) <= 2000
        ):
            raise ValueError("invalid_instruction")
        if set(args) - {"kind", "instruction", "target_person_id"}:
            raise ValueError("invalid_job_fields")
        if kind == "person" and not isinstance(args.get("target_person_id"), str):
            raise ValueError("target_person_required")
        with self.db.transaction() as c:
            row = c.execute(
                "SELECT * FROM scopes WHERE session_id=? AND enabled=1", (session,)
            ).fetchone()
            if not row:
                raise PermissionError("unbound_session")
            if c.execute(
                "SELECT 1 FROM epoch_blocks WHERE session_id=?", (session,)
            ).fetchone():
                raise Conflict(ERROR)
            prior = c.execute(
                "SELECT * FROM jobs WHERE operation_id=?", (operation,)
            ).fetchone()
            if prior:
                if prior["session_id"] != session or prior["payload"] != encode(args):
                    raise Conflict("job_operation_conflict")
                return {
                    "job_id": operation,
                    "status": prior["status"],
                    "accepted": True,
                }
            seq = c.execute(
                "SELECT max(seq) FROM inputs WHERE scope=? AND "
                + (
                    "status='complete'"
                    if rotation
                    else "status IN ('running','complete','uncertain')"
                ),
                (row["scope"],),
            ).fetchone()[0]
            if not seq:
                raise ValueError("complete_conversation_required")
            people = self._people(c, row, seq)
            if kind == "person" and args["target_person_id"] not in people:
                raise PermissionError("unknown_scope_person")
            key = (row["bot_id"], row["scope_type"], row["scope_id"])
            marker = c.execute(
                'SELECT generation FROM deletion_markers WHERE bot_id=? AND scope_type=? AND '
                "scope_id=? AND kind='scope' AND record_id='*'",
                key,
            ).fetchone()
            c.execute(
                'INSERT INTO jobs(operation_id,scope,session_id,generation,kind,payload,status,'
                'created_at) VALUES(?,?,?,?,?,?,?,?)',
                (
                    operation,
                    row["scope"],
                    session,
                    row["generation"],
                    kind,
                    encode(args),
                    "queued",
                    now(),
                ),
            )
            c.execute(
                'INSERT INTO extraction_tasks(job_id,child_session,input_seq,epoch,'
                'deletion_generation) VALUES(?,?,?,?,?)',
                (
                    operation,
                    "pw-extract-" + uuid.uuid4().hex,
                    seq,
                    row["epoch"],
                    marker[0] if marker else 0,
                ),
            )
            if manual:
                boundary = c.execute(
                    "SELECT cursor FROM input_turn_boundaries WHERE session_id=? AND input_seq=?",
                    (session, seq),
                ).fetchone()
                if boundary:
                    snapshot = dict(
                        cursor=boundary[0],
                        input_seq=seq,
                        parent=session,
                        **self._snapshot(c, row, seq),
                    )
                    c.execute(
                        "UPDATE jobs SET snapshot_cursor=? WHERE operation_id=?",
                        (boundary[0], operation),
                    )
                    c.execute(
                        "UPDATE extraction_tasks SET snapshot_json=? WHERE job_id=?",
                        (encode(snapshot), operation),
                    )
            phases = (
                ["event", "profile", "knowledge"]
                if kind == "all"
                else ["profile" if kind == "person" else "knowledge"]
            )
            if rotation:
                phases.append("summary")
                c.execute(
                    'INSERT INTO rotations(job_id,scope,old_session,old_epoch,old_generation,'
                    'new_session,status,created_at) VALUES(?,?,?,?,?,?,?,?)',
                    (
                        operation,
                        row["scope"],
                        session,
                        row["epoch"],
                        row["generation"],
                        "pw-" + uuid.uuid4().hex,
                        "extracting",
                        now(),
                    ),
                )
            c.executemany(
                "INSERT INTO extraction_stages(job_id,position,phase) VALUES(?,?,?)",
                [(operation, i, phase) for i, phase in enumerate(phases)],
            )
        return {"job_id": operation, "status": "queued", "accepted": True}

    def _people(self, c, row, seq):
        key = (row["bot_id"], row["scope_type"], row["scope_id"])
        people = {
            r[0]
            for r in c.execute(
                'SELECT person_id FROM person_profiles WHERE bot_id=? AND scope_type=? AND '
                'scope_id=? UNION SELECT person_id FROM person_memories_long_term WHERE bot_id=? '
                'AND scope_type=? AND scope_id=?',
                (*key, *key),
            )
        }
        for item in c.execute(
            "SELECT payload FROM inputs WHERE scope=? AND seq<=?", (row["scope"], seq)
        ):
            person = json.loads(item[0]).get("sender_id")
            if person:
                people.add(person)
        people.discard(row["bot_id"])
        return sorted(people)

    def _snapshot(self, c, row, seq):
        key = (row["bot_id"], row["scope_type"], row["scope_id"])
        revisions = {}
        for kind, table, ident in [
            ("event", "event_memories", "event_id"),
            ("profile", "person_profiles", "person_id"),
        ]:
            revisions[kind] = [
                dict(r)
                for r in c.execute(
                    f"SELECT {ident} AS id,revision FROM {table} WHERE bot_id=? AND scope_type=? AND scope_id=?",
                    key,
                )
            ]
        revisions["knowledge"] = self.app.memory._read(c, key, "knowledge", "scope")[
            "revision"
        ]
        from .recall import documents
        return {"people": self._people(c, row, seq), "revision_snapshot": revisions, "visible_memory_ids":list(documents(c,key))}

    def boundary(self, session, args):
        with self.db.transaction() as c:
            row = c.execute(
                "SELECT * FROM scopes WHERE session_id=?", (session,)
            ).fetchone()
            if not row:
                raise PermissionError("stale_parent")
            c.execute(
                'INSERT INTO input_turn_boundaries VALUES(?,?,?) ON CONFLICT(session_id,'
                'input_seq) DO UPDATE SET cursor=max(cursor,excluded.cursor)',
                (session, args["input_seq"], args["cursor"]),
            )
            jobs = c.execute(
                'SELECT j.operation_id,t.child_session FROM jobs j JOIN extraction_tasks t ON '
                't.job_id=j.operation_id WHERE j.session_id=? AND t.input_seq=? AND '
                'j.snapshot_cursor IS NULL',
                (session, args["input_seq"]),
            ).fetchall()
            for job in jobs:
                snapshot = dict(
                    cursor=args["cursor"],
                    input_seq=args["input_seq"],
                    parent=session,
                    child=job["child_session"],
                    **self._snapshot(c, row, args["input_seq"]),
                )
                c.execute(
                    "UPDATE jobs SET snapshot_cursor=? WHERE operation_id=?",
                    (args["cursor"], job["operation_id"]),
                )
                c.execute(
                    "UPDATE extraction_tasks SET snapshot_json=? WHERE job_id=?",
                    (encode(snapshot), job["operation_id"]),
                )
        return {"bound": len(jobs)}

    def get(self, job_id):
        with self.db.transaction(read_only=True) as c:
            row = c.execute(
                'SELECT j.*,t.child_session,t.input_seq,t.epoch,t.snapshot_json,t.attempt,'
                't.deletion_generation,t.notification FROM jobs j JOIN extraction_tasks t ON '
                't.job_id=j.operation_id WHERE j.operation_id=?',
                (job_id,),
            ).fetchone()
            if not row:
                raise ValueError("unknown_job")
            return dict(row)

    def retry(self, job_id):
        with self.db.transaction() as c:
            job = c.execute(
                "SELECT * FROM jobs WHERE operation_id=?", (job_id,)
            ).fetchone()
            if not job:
                raise ValueError("unknown_job")
            self._bound(c, job)
            if c.execute(
                "SELECT 1 FROM epoch_blocks WHERE session_id=?", (job["session_id"],)
            ).fetchone():
                raise Conflict(ERROR)
            if job["status"] not in ("failed", "interrupted"):
                raise Conflict("job_not_retryable")
            c.execute(
                "UPDATE jobs SET status='queued',error='' WHERE operation_id=?",
                (job_id,),
            )
            c.execute(
                "UPDATE extraction_tasks SET notification='pending' WHERE job_id=?",
                (job_id,),
            )
        return {"job_id": job_id, "status": "queued"}

    def tool(self, session, method, args, operation):
        if method == "apply_persona_evolution":
            from .evolution import apply
            return apply(self.app,session,args,operation)
        error = None
        try:
            if method not in WRITE_TOOLS:
                return self._tool(session, method, args, operation)
            # Publish failure before releasing the writer lock. A concurrent complete
            # cannot slip between a rolled-back write and its failure ledger entry.
            with self.db.transaction() as c:
                c.execute('SAVEPOINT memory_write')
                try:
                    result = self._tool(session, method, args, operation, _connection=c)
                except ValueError as caught:
                    c.execute('ROLLBACK TO memory_write')
                    error = caught
                    failure_id = self._attempt(c, session, method, args, operation, str(caught))
                    if failure_id:error.failure_id = failure_id
                finally:
                    c.execute('RELEASE memory_write')
            if error is not None:raise error
            return result
        except PermissionError as error:
            if method not in WRITE_TOOLS or isinstance(error, WriteDenied):
                raise
            with self.db.transaction(read_only=True) as c:
                job = c.execute(
                    'SELECT j.phase FROM jobs j JOIN extraction_tasks t ON t.job_id=j.operation_id '
                    'WHERE t.child_session=?', (session,),
                ).fetchone()
            raise WriteDenied(method, "extract" if job else "unbound",
                              job["phase"] if job else None, str(error)) from None

    def _attempt(self, c, session, method, args, operation, error):
        from .write_errors import public_error
        job = c.execute('SELECT j.operation_id,j.phase,j.status FROM jobs j JOIN extraction_tasks t ON t.job_id=j.operation_id WHERE t.child_session=?', (session,)).fetchone()
        if not job or job['status'] != 'running' or job['phase'] != WRITE_TOOLS[method]:return
        stage=c.execute('SELECT status FROM extraction_stages WHERE job_id=? AND phase=?',(job['operation_id'],job['phase'])).fetchone()
        if not stage or stage[0]=='complete':return
        values=args if isinstance(args,dict) else {}
        create = method=='apply_event_memory' or (method=='apply_knowledge_memory' and values.get('action')!='revoke')
        if create:
            # Stable across an identical failed request, distinct across candidates,
            # even when a caller incorrectly reuses an operation with changed args.
            target = 'mwf_' + fingerprint([job['operation_id'],job['phase'],method,operation,args]) if error else 'commit:'+operation
        else:
            target = str(values.get('id','missing')) if WRITE_TOOLS[method]=='profile' else str(values.get('entry_id','missing'))
        c.execute('INSERT INTO memory_write_attempts(job_id,phase,operation_id,method,target,error,resolved,created_at) VALUES(?,?,?,?,?,?,?,?)',
                  (job['operation_id'],job['phase'],operation,method,target,public_error(error)[0] if error else '',int(not error),now()))
        if not error and not create:
            c.execute('UPDATE memory_write_attempts SET resolved=1 WHERE job_id=? AND phase=? AND method=? AND target=?', (job['operation_id'],job['phase'],method,target))
        return target if create and error else None

    def _corrections(self, c, job, method, args):
        ids=args.get('corrects_failures',[])
        for failure_id in ids:
            if not failure_id.startswith('mwf_') or not c.execute(
                'SELECT 1 FROM memory_write_attempts WHERE job_id=? AND phase=? AND method=? AND target=? AND resolved=0 AND error<>\'\'',
                (job['operation_id'],job['phase'],method,failure_id)).fetchone():
                raise Conflict('invalid_correction_reference')
        return ids

    def _tool(self, session, method, args, operation, _connection=None):
        from contextlib import nullcontext
        with (nullcontext(_connection) if _connection is not None else self.db.transaction()) as c:
            job = c.execute(
                'SELECT j.*,t.input_seq,t.snapshot_json,t.deletion_generation FROM jobs j JOIN '
                'extraction_tasks t ON t.job_id=j.operation_id WHERE t.child_session=?',
                (session,),
            ).fetchone()
            if not job or job["status"] != "running":
                raise PermissionError("inactive_extract_binding")
            row = self._bound(c, job)
            # Older unfinished v402 attempts have a shared create label. Expose
            # individual correction IDs, without guessing that old resolved rows
            # were or were not genuine corrections.
            for legacy in c.execute("SELECT seq,phase,method,operation_id FROM memory_write_attempts WHERE job_id=? AND target='create' AND resolved=0 AND error<>''",(job['operation_id'],)).fetchall():
                token='mwf_'+fingerprint(['legacy',job['operation_id'],dict(legacy)])
                c.execute('UPDATE memory_write_attempts SET target=? WHERE seq=?',(token,legacy['seq']))
            key = (row["bot_id"], row["scope_type"], row["scope_id"])
            if method == "recall_check":
                return {"valid": True}
            if method == "recall_observe":
                return self.app.recall.observe(session, args, operation, _connection=c)
            if job["phase"] == "evolution":raise PermissionError("evolution_tool_only")
            if method == "read_memory":
                from .context_payloads import tool_result

                return tool_result(
                    c,
                    session,
                    method,
                    args,
                    self._read(c, job, row, args),
                    writing=True,
                )
            phase = job["phase"]
            if phase == "summary" and method == "complete_memory_stage":
                raise PermissionError("summary_completed_only_by_saved_result")
            if phase == "summary" and method == "send_group_message":
                raise WriteDenied(method, "extract", phase, "summary_cannot_send")
            if method == "complete_memory_stage":
                stage = c.execute(
                    "SELECT * FROM extraction_stages WHERE job_id=? AND phase=?",
                    (job["operation_id"], phase),
                ).fetchone()
                if not stage:
                    raise PermissionError("inactive_extract_stage")
                commits = c.execute(
                    "SELECT count(*) FROM extraction_commits WHERE job_id=? AND phase=?",
                    (job["operation_id"], phase),
                ).fetchone()[0]
                if c.execute('SELECT 1 FROM memory_write_attempts WHERE job_id=? AND phase=? AND resolved=0 LIMIT 1',(job['operation_id'],phase)).fetchone():
                    error=Conflict('unresolved_write_failure')
                    error.failure_ids=[r[0] for r in c.execute("SELECT DISTINCT target FROM memory_write_attempts WHERE job_id=? AND phase=? AND resolved=0 AND target LIKE 'mwf_%' ORDER BY target LIMIT 20",(job['operation_id'],phase))]
                    raise error
                outcome = args.get("outcome")
                if outcome not in ("committed", "no_change") or (
                    outcome == "committed"
                ) != bool(commits):
                    raise Conflict("stage_outcome_mismatch")
                if stage["status"] == "complete" and stage["outcome"] != outcome:
                    raise Conflict("stage_already_complete")
                c.execute(
                    "UPDATE extraction_stages SET status='complete',outcome=? WHERE job_id=? AND phase=?",
                    (outcome, job["operation_id"], phase),
                )
                return {
                    "phase": phase,
                    "status": "complete",
                    "outcome": outcome,
                    "commits": commits,
                }
            if method not in WRITE_TOOLS:
                raise PermissionError("extract_tool_denied")
            stage = c.execute(
                "SELECT status FROM extraction_stages WHERE job_id=? AND phase=?",
                (job["operation_id"], phase),
            ).fetchone()
            if not stage:
                raise PermissionError("inactive_extract_stage")
            if stage[0] == "complete":
                raise PermissionError("stage_closed")
            kind = WRITE_TOOLS[method]
            if phase != kind:
                raise PermissionError("phase_write_denied")
            original_args = args
            args = normalize_write(method, args)
            kind = args['kind']
            digest = fingerprint(args)
            prior = c.execute('SELECT * FROM extraction_commits WHERE operation_id=?',(operation,)).fetchone()
            if prior:
                if prior['job_id'] != job['operation_id'] or prior['fingerprint'] != digest:
                    raise Conflict('commit_operation_conflict')
                from .context_payloads import tool_result
                return tool_result(c,session,method,args,json.loads(prior['result_json']),writing=True)
            corrections = self._corrections(c, job, method, args)
            action = args.get('action',args.get('value',{}).get('action','apply'))
            target = args.get('id',args.get('entry_id'))
            profile_generation = None
            if kind=='profile':
                people=json.loads(job['snapshot_json'])['people']
                intent=json.loads(job['payload'])
                if target not in people or (job['kind']=='person' and target!=intent['target_person_id']):
                    raise PermissionError('target_person_denied')
            if kind=='profile' or (kind=='knowledge' and action=='revoke'):
                read=c.execute('SELECT * FROM extraction_reads WHERE job_id=? AND kind=? AND target=?',(job['operation_id'],kind,target)).fetchone()
                if not read or read['revision']!=args['expected_revision']:
                    raise Conflict('read_before_write_required')
                profile_generation=read['profile_generation']
            if kind=='event':
                target='evt_'+uuid.uuid4().hex
                revision=0
                value=dict(args['value'])
            elif kind=='knowledge':
                old=self.app.memory._read(c,key,'knowledge','scope')
                revision=old['revision']
                entries=[dict(entry_id=e['entry_id'],category=e['category'],text=e['text'],basis=e['basis'],status=e['status'],keywords=json.loads(e['keywords_json'])) for e in old['entries']]
                if action=='create':
                    target='kn_'+uuid.uuid4().hex
                    entries.append(dict(args['value'],entry_id=target,status='active'))
                else:
                    if revision!=args['expected_revision']:raise Conflict('revision_conflict')
                    entry=next((e for e in entries if e['entry_id']==target),None)
                    if entry is None:raise ValueError('target_not_found')
                    if entry['status']=='revoked':raise ValueError('target_already_revoked')
                    entry['status']='revoked'
                value={'entries':entries}
            else:
                revision=args['expected_revision']
                value=dict(args['value']);value.pop('action',None)
                if action=='delete':value=self._deleted(c,key,kind,target)
            from .job_validation import validate_content
            if action not in ('delete','revoke'):
                validate_content(kind,args['value'] if kind=='knowledge' else value,json.loads(job['snapshot_json'])['people'],row['bot_id'])
            result=self.app.memory.apply(key,kind,'scope' if kind=='knowledge' else target,revision,value,operation,
                job['deletion_generation'],profile_generation,_connection=c)
            if kind=='knowledge':result=dict(result,id=target,entry_id=target)
            c.execute(
                "INSERT INTO extraction_commits VALUES(?,?,?,?,?,?,?,?)",
                (
                    operation,
                    job["operation_id"],
                    phase,
                    kind,
                    target,
                    digest,
                    encode(result),
                    now(),
                ),
            )
            self._attempt(c, session, method, original_args, operation, '')
            for failure_id in corrections:
                c.execute('UPDATE memory_write_attempts SET resolved=1 WHERE job_id=? AND phase=? AND method=? AND target=? AND resolved=0',
                          (job['operation_id'],phase,method,failure_id))
            from .context_payloads import tool_result

            return tool_result(c, session, method, args, result, writing=True)

    def _deleted(self, c, key, kind, target):
        old = self.app.memory._read(c, key, kind, target)
        if not old["revision"] and not (
            kind == "profile" and old.get("legacy_description") is not None
        ):
            raise ValueError("missing_memory")
        if kind in ("event",):
            if not old["revision"]:
                raise ValueError("missing_memory")
            return dict(
                summary=old["summary"],
                period_start=old["period_start"],
                period_end=old["period_end"],
                participants=json.loads(old["participants_json"]),
                keywords=json.loads(old["keywords_json"]),
                entries=json.loads(old["entries_json"]),
                memory_status="deleted",
                extraction_status=old["extraction_status"],
            )
        entries = []
        for item in old["entries"]:
            entry = {k: item[k] for k in ("entry_id", "category", "text", "basis")}
            entry.update(status="revoked")
            if kind == "profile":
                entry["in_current"] = False
            if kind == "knowledge":
                entry["keywords"] = json.loads(item["keywords_json"])
            entries.append(entry)
        return dict(
            entries=entries, **({"clear_legacy": True} if kind == "profile" else {})
        )

    def _read(self, c, job, row, args):
        from .recall import validate_read, search
        validate_read(args)
        key = (row['bot_id'],row['scope_type'],row['scope_id'])
        if 'query' in args:
            visible=set(json.loads(job['snapshot_json']).get('visible_memory_ids',[]))
            visible.update(r['kind']+':'+r['target'] for r in c.execute('SELECT kind,target FROM extraction_commits WHERE job_id=?',(job['operation_id'],)))
            return search(c,key,args,visible=visible)
        kind, target = args["kind"], args.get("id")
        key = (row["bot_id"], row["scope_type"], row["scope_id"])
        if not target:
            return summaries(self.app, key, kind, args.get("offset", 0))
        result = read_detail(
            self.app,
            key,
            kind,
            target,
            self.app.prompts.freeze("job:" + job["operation_id"], c),
        )
        c.execute(
            'INSERT INTO extraction_reads VALUES(?,?,?,?,?) ON CONFLICT(job_id,kind,target) '
            'DO UPDATE SET revision=excluded.revision,'
            'profile_generation=excluded.profile_generation',
            (
                job["operation_id"],
                kind,
                target,
                result["revision"],
                result.get("profile_generation", 0),
            ),
        )
        return result

    # claim/attempt与模板冻结同一短事务；崩溃后不能把首次绑定退回启动默认。
    def run(self, job_id):
        job = self.get(job_id)
        claimed = False
        try:
            if blocked(self.app, job["session_id"]):
                raise RuntimeError(ERROR)
            with self.db.transaction() as c:
                self._bound(c, job)
                if c.execute(
                    "SELECT 1 FROM jobs WHERE scope=? AND status='running' AND operation_id!=?",
                    (job["scope"], job_id),
                ).fetchone():
                    return
                if not c.execute(
                    "UPDATE jobs SET status='running',error='' WHERE operation_id=? AND status='queued'",
                    (job_id,),
                ).rowcount:
                    return
                c.execute(
                    "UPDATE extraction_tasks SET attempt=attempt+1,notification='pending' WHERE job_id=?",
                    (job_id,),
                )
                # 首次使用与领取原子提交；崩溃不能留下 running 但未绑定的 P5 任务。
                templates = self.app.prompts.freeze("job:" + job_id, c)
            claimed = True
            dsh = self.app._ensure_dsh()
            if job["session_id"] not in self.app.opened:
                dsh.request("open", session=job["session_id"], resume=True)
                self.app.opened.add(job["session_id"])
            snapshot = dsh.request(
                "fork_job",
                session=job["session_id"],
                child=job["child_session"],
                input_seq=job["input_seq"],
                cursor=job["snapshot_cursor"],
                operation=job_id,
            )
            with self.db.transaction() as c:
                self._bound(c, job)
                old = c.execute(
                    "SELECT snapshot_json FROM extraction_tasks WHERE job_id=?",
                    (job_id,),
                ).fetchone()[0]
                if old:
                    if json.loads(old)["cursor"] != snapshot["cursor"]:
                        raise Conflict("snapshot_changed")
                else:
                    row = c.execute(
                        "SELECT * FROM scopes WHERE scope=?", (job["scope"],)
                    ).fetchone()
                    snapshot.update(self._snapshot(c, row, job["input_seq"]))
                    c.execute(
                        "UPDATE extraction_tasks SET snapshot_json=? WHERE job_id=?",
                        (encode(snapshot), job_id),
                    )
                c.execute(
                    "UPDATE jobs SET snapshot_cursor=? WHERE operation_id=?",
                    (snapshot["cursor"], job_id),
                )
            while True:
                with self.db.transaction() as c:
                    self._bound(c, job)
                    stage = c.execute(
                        "SELECT * FROM extraction_stages WHERE job_id=? AND status!='complete' ORDER BY position LIMIT 1",
                        (job_id,),
                    ).fetchone()
                    if not stage:
                        c.execute(
                            "UPDATE jobs SET status='complete',error='' WHERE operation_id=?",
                            (job_id,),
                        )
                        break
                    c.execute(
                        "UPDATE jobs SET phase=? WHERE operation_id=?",
                        (stage["phase"], job_id),
                    )
                    commits = [
                        dict(r)
                        for r in c.execute(
                            "SELECT kind,target,result_json FROM extraction_commits WHERE job_id=?",
                            (job_id,),
                        )
                    ]
                if stage["phase"] == "evolution":
                    from .evolution import run
                    try:run(self.app,job,dsh)
                    except Exception:
                        with self.db.transaction(read_only=True) as c:
                            if c.execute("SELECT status FROM persona_evolutions WHERE job_id=?",(job_id,)).fetchone()[0] == "running":raise
                elif stage["phase"] == "summary":
                    SUMMARY = templates["summary"]
                    limit = self.app.config.get()["rotation"]["summary_max_chars"]
                    result = dsh.request(
                        "summarize",
                        session=job["child_session"],
                        data=dict(
                            job_id=job_id,
                            cursor=self.get(job_id)["snapshot_cursor"],
                            instruction=SUMMARY,
                            max_chars=limit,
                        ),
                        max_chars=limit,
                    )
                    text = result.get("text")
                    if (
                        not isinstance(text, str)
                        or not text.strip()
                        or len(text) > limit
                    ):
                        raise ValueError("invalid_summary")
                    self.save_summary(job_id, job, text)
                else:
                    dsh.request(
                        "extract_stage",
                        session=job["child_session"],
                        phase=stage["phase"],
                        data=prompt(job, stage["phase"], commits, templates),
                    )
                with self.db.transaction(read_only=True) as c:
                    state = c.execute(
                        "SELECT status FROM extraction_stages WHERE job_id=? AND phase=?",
                        (job_id, stage["phase"]),
                    ).fetchone()[0]
                if state != "complete":
                    raise Conflict("stage_completion_required")
        except Exception as error:
            record(self.app, job["session_id"], error)
            with self.db.transaction() as c:
                c.execute(
                    "UPDATE jobs SET status='failed',error=? WHERE operation_id=? AND status IN ('queued','running')",
                    (
                        ERROR
                        if str(error) == ERROR
                        else type(error).__name__ + ":" + str(error)[:120]
                        if isinstance(error, (ValueError, PermissionError))
                        else str(error)
                        if str(error) in ERROR_CODES
                        else "runtime_interrupted_retry_required",
                        job_id,
                    ),
                )
            if claimed:
                with self.db.transaction() as c:
                    c.execute("UPDATE extraction_stages SET status='failed',outcome=CASE WHEN EXISTS(SELECT 1 FROM extraction_commits e WHERE e.job_id=extraction_stages.job_id AND e.phase=extraction_stages.phase) THEN 'partial' ELSE 'failed' END WHERE job_id=? AND status!='complete'",(job_id,))
        finally:
            if claimed:
                if self.app.dsh and self.app.dsh.process.poll() is None:
                    try:
                        self.app.dsh.request(
                            "release_job", session=job["child_session"], timeout=5
                        )
                    except Exception:
                        pass
                try:
                    self.notify(job["session_id"])
                except Exception:
                    pass

    def save_summary(self, job_id, job, text):
        with self.db.transaction() as c:
            row = self._bound(c, job)
            current = self.get(job_id)
            existing = c.execute(
                "SELECT digest FROM conversation_summaries WHERE job_id=?", (job_id,)
            ).fetchone()
            if existing and existing[0] != fingerprint(text):
                raise Conflict("summary_result_conflict")
            c.execute(
                "INSERT OR IGNORE INTO conversation_summaries VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    row["bot_id"],
                    row["scope"],
                    job["session_id"],
                    job["epoch"],
                    current["snapshot_cursor"],
                    json.loads(
                        c.execute(
                            "SELECT versions_json FROM prompt_bindings WHERE owner=?",
                            ("job:" + job_id,),
                        ).fetchone()[0]
                    )["summary"],
                    1,
                    text,
                    fingerprint(text),
                    now(),
                ),
            )
            c.execute(
                "UPDATE extraction_stages SET status='complete',outcome='summarized' WHERE "
                "job_id=? AND phase='summary'",
                (job_id,),
            )
            from .evolution import prepare
            prepare(self.app,c,dict(job,operation_id=job_id),row["bot_id"],current["snapshot_cursor"])

    def notify(self, session):
        with self.db.transaction(read_only=True) as c:
            if c.execute(
                "SELECT 1 FROM rotations WHERE old_session=? AND status IN ('preparing','failed','complete')",
                (session,),
            ).fetchone():
                return
            jobs = c.execute(
                'SELECT j.operation_id,t.attempt FROM jobs j JOIN extraction_tasks t ON '
                't.job_id=j.operation_id JOIN scopes s ON s.session_id=j.session_id WHERE '
                "j.session_id=? AND j.status IN ('complete','failed','interrupted') AND "
                "t.notification='pending'",
                (session,),
            ).fetchall()
        for item in jobs:
            job = self.get(item["operation_id"])
            if job["status"] not in ("complete", "failed", "interrupted"):
                continue
            with self.db.transaction(read_only=True) as c:
                self._bound(c, job)
                commits = [
                    json.loads(r[0])
                    for r in c.execute(
                        "SELECT result_json FROM extraction_commits WHERE job_id=?",
                        (job["operation_id"],),
                    )
                ]
                stages = [
                    dict(r)
                    for r in c.execute(
                        "SELECT phase,status,outcome FROM extraction_stages WHERE job_id=? ORDER BY position",
                        (job["operation_id"],),
                    )
                ]
            result = {
                "job_id": job["operation_id"],
                "status": job["status"],
                "stages": stages,
                "commits": commits,
                "error": job["error"],
                "meaning": self.app.prompts.freeze("job:" + job["operation_id"])[
                    "job_result"
                ],
            }
            self.app._ensure_dsh().request(
                "job_notice",
                session=session,
                job=job["operation_id"]
                + ":"
                + str(job["attempt"])
                + ":"
                + job["status"],
                data=result,
            )
            with self.db.transaction() as c:
                c.execute(
                    "UPDATE extraction_tasks SET notification='delivered' WHERE job_id=? AND "
                    'attempt=? AND EXISTS(SELECT 1 FROM jobs WHERE operation_id=? AND status=?)',
                    (
                        job["operation_id"],
                        job["attempt"],
                        job["operation_id"],
                        job["status"],
                    ),
                )

    def view(self, key):
        with self.db.transaction(read_only=True) as c:
            rows = [
                dict(r)
                for r in c.execute(
                    'SELECT j.*,t.child_session,t.attempt,t.notification FROM jobs j JOIN '
                    'extraction_tasks t ON t.job_id=j.operation_id WHERE j.scope=? ORDER BY j.rowid '
                    'DESC LIMIT 100',
                    (key,),
                )
            ]
            for row in rows:
                row["stages"] = [
                    dict(r)
                    for r in c.execute(
                        "SELECT phase,status,outcome FROM extraction_stages WHERE job_id=? ORDER BY position",
                        (row["operation_id"],),
                    )
                ]
                row["commits"] = [
                    dict(r)
                    for r in c.execute(
                        "SELECT phase,kind,target,result_json FROM extraction_commits WHERE job_id=?",
                        (row["operation_id"],),
                    )
                ]
                row['write_attempts']=[dict(r) for r in c.execute("SELECT phase,method,target,CASE WHEN target LIKE 'mwf_%' THEN target ELSE NULL END AS failure_id,error,resolved FROM memory_write_attempts WHERE job_id=? ORDER BY seq",(row['operation_id'],))]
            return {"jobs": rows}


def summaries(app, key, kind, offset):
    rows = app.memory.list(key, kind, limit=20, offset=offset)
    items = []
    for row in rows:
        ident = row.get("person_id") or row.get("event_id") or row.get("entry_id")
        items.append(
            {
                "id": ident,
                "revision": row.get("revision"),
                "summary": str(
                    row.get("summary")
                    or row.get("text")
                    or row.get("display_name")
                    or row.get("legacy_description")
                    or ""
                )[:240],
                "status": row.get("memory_status", row.get("status", "active")),
            }
        )
    if kind == "knowledge":
        revision = app.memory.read(key, kind, "scope")["revision"]
        for item in items:
            item["revision"] = revision
    return {
        "memories": items,
        "next_offset": offset + len(items) if len(items) == 20 else None,
        "write_id": "scope" if kind == "knowledge" else None,
    }


def read_detail(app, key, kind, target, templates=None):
    result = app.memory.read(key, kind, target)
    if kind == "knowledge" and target != "scope":
        result["entries"] = [
            item for item in result["entries"] if item["entry_id"] == target
        ]
        if not result['entries']:raise ValueError('target_not_found')
        result["partial"] = True
        result["write_id"] = target
        result["instruction"] = (
            templates["knowledge_read"]
            if templates
            else app.prompts.current("knowledge_read")
        )
    return result
