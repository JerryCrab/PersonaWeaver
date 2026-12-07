"""按scope授权的观察查询；只读SQLite和制品，不唤醒模型或恢复任务。"""
import json
from .storage import fingerprint, now
from .request_artifacts import body
from .request_stats import usage_summary


def authorize(app, query):
    from .history import view

    catalog = view(app, {k: query[k] for k in ("bot_id", "scope_type", "scope_id")})
    session = query["session"]
    if session not in {x["session_id"] for x in catalog["sessions"]}:
        raise PermissionError("session_outside_scope")
    return session


def view(app, query):
    session = authorize(app, query)
    with app.db.transaction(read_only=True) as c:
        if query.get("request"):
            return request_detail(app, c, session, query)
        version = observation_version(c, session)
        if query.get("since") == version:
            return dict(unchanged=True, version=version)
        before = int(query.get("before", 2 ** 63 - 1))
        limit = int(query.get("limit", 20))
        if not 1 <= limit <= 50 or before < 0:
            raise ValueError("invalid_request_cursor")
        rows = c.execute(
            'SELECT rowid AS seq,id,session_id,turn,step,attempt,body_hash,body_bytes,status,'
            "metadata_json,json_set(output_json,'$.output',"
            "substr(coalesce(json_extract(output_json,'$.output'),''),1,1000)) AS "
            "output_json,json_remove(stats_json,'$.items') AS stats_json,created_at,"
            'updated_at FROM model_requests WHERE session_id=? AND rowid<? ORDER BY rowid '
            'DESC LIMIT ?',
            (session, before, limit + 1),
        ).fetchall()
        all_rows = c.execute(
            "SELECT status,json_object('usage',json_extract(output_json,'$.usage')) AS "
            'output_json FROM model_requests WHERE session_id=?',
            (session,),
        ).fetchall()
        items = [request_item(c, session, row) for row in rows[:limit]]
        surface = c.execute(
            "SELECT * FROM observation_surfaces WHERE session_id=?", (session,)
        ).fetchone()
        events = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM observation_events WHERE session_id=? AND seq>? ORDER BY seq LIMIT 100",
                (session, int(query.get("events_after", -1))),
            )
        ]
        activities = [
            dict(r)
            for r in c.execute(
                'SELECT seq,type,time FROM observation_events WHERE session_id=? AND step IS '
                'NULL ORDER BY seq DESC LIMIT 20',
                (session,),
            )
        ]
        jobs = [
            dict(r)
            for r in c.execute(
                'SELECT operation_id,status,phase FROM jobs WHERE session_id=? OR operation_id '
                'IN (SELECT job_id FROM extraction_tasks WHERE child_session=?) ORDER BY rowid '
                'DESC LIMIT 5',
                (session, session),
            )
        ]
        rotations = [
            dict(r)
            for r in c.execute(
                "SELECT status,error FROM rotations WHERE old_session=? OR new_session=? ORDER BY rowid DESC LIMIT 5",
                (session, session),
            )
        ]
        is_current = bool(
            c.execute("SELECT 1 FROM scopes WHERE session_id=?", (session,)).fetchone()
        )
        pressure = c.execute(
            'SELECT p.status,p.reason FROM scope_pressure p JOIN scopes s ON s.scope=p.scope '
            'WHERE s.session_id=?',
            (session,),
        ).fetchone()
        return dict(
            rotations=rotations,
            is_current=is_current,
            pressure=dict(pressure) if pressure else None,
            activities=activities,
            version=version,
            surface=dict(
                value=json.loads(surface["value_json"]),
                updated_at=surface["updated_at"],
            )
            if surface
            else None,
            events=events,
            jobs=jobs,
            items=items,
            next=items[-1]["seq"] if len(rows) > limit else None,
            usage=usage_summary(all_rows),
            updated_at=now(),
        )


def observation_version(c, session):
    """同一只读事务的变更指纹；包括输出、事件和发送账本，避免详情停留旧值。"""
    runtime_state = [
        tuple(r)
        for r in c.execute(
            "SELECT status,error FROM rotations WHERE old_session=? OR new_session=?",
            (session, session),
        )
    ] + [
        tuple(r)
        for r in c.execute(
            'SELECT p.status,p.reason FROM scope_pressure p JOIN scopes s ON s.scope=p.scope '
            'WHERE s.session_id=?',
            (session,),
        )
    ]
    return fingerprint(
        [
            runtime_state,
            tuple(
                c.execute(
                    "SELECT count(*),max(seq) FROM observation_events WHERE session_id=?",
                    (session,),
                ).fetchone()
            ),
            [
                tuple(r)
                for r in c.execute(
                    'SELECT operation_id,status,platform_message_id FROM deliveries WHERE '
                    'session_id=? ORDER BY operation_id',
                    (session,),
                )
            ],
            tuple(
                c.execute(
                    "SELECT count(*),max(updated_at) FROM model_requests WHERE session_id=?",
                    (session,),
                ).fetchone()
            ),
            tuple(
                c.execute(
                    "SELECT updated_at FROM observation_surfaces WHERE session_id=?",
                    (session,),
                ).fetchone()
                or []
            ),
            [
                tuple(r)
                for r in c.execute(
                    'SELECT status,phase FROM jobs WHERE session_id=? OR operation_id IN (SELECT '
                    'job_id FROM extraction_tasks WHERE child_session=?)',
                    (session, session),
                )
            ],
        ]
    )


def request_detail(app, c, session, query):
    """output_only避免轮询重新解压原图body；权限已在入口核对。"""
    row = c.execute(
        "SELECT * FROM model_requests WHERE session_id=? AND id=?",
        (session, query["request"]),
    ).fetchone()
    if not row:
        raise FileNotFoundError("request_not_found")
    if query.get("output_only") == "1":
        return {
            "output": json.loads(row["output_json"]),
            "updated_at": row["updated_at"],
            "status": row["status"],
        }
    return {
        "raw": body(app, row["body_hash"]),
        "hash": row["body_hash"],
        "stats": json.loads(row["stats_json"]),
        "output": json.loads(row["output_json"]),
    }


def request_item(c, session, row):
    """同一步重试只让最后尝试拥有工具事件，避免重复归属及计数。"""
    item = dict(row)
    for k in ("metadata", "output", "stats"):
        item[k] = json.loads(item.pop(k + "_json"))
    item["stats"].pop("items", None)
    item["output"]["output"] = item["output"].get("output", "")[:1000]
    item["event_start"] = item["step"]
    end = c.execute(
        'SELECT min(seq) FROM observation_events WHERE session_id=? AND seq>? AND type '
        "IN ('step/start','turn/start')",
        (session, item["step"] if item["step"] is not None else -1),
    ).fetchone()[0]
    if end is None:
        end = c.execute(
            "SELECT max(seq)+1 FROM observation_events WHERE session_id=?",
            (session,),
        ).fetchone()[0]
    item["event_end"] = end
    item["events_owner"] = not bool(
        c.execute(
            "SELECT 1 FROM model_requests WHERE session_id=? AND step IS ? AND rowid>? LIMIT 1",
            (session, item["step"], item["seq"]),
        ).fetchone()
    )
    item["tool_count"] = (
        c.execute(
            "SELECT count(*) FROM observation_events WHERE session_id=? AND step=? AND type='tool/call'",
            (session, item["step"]),
        ).fetchone()[0]
        if item["events_owner"]
        else 0
    )
    return item
