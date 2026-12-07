"""请求证据写入及事件索引同步；此索引不驱动执行或重发。

制品IO和统计在写事务外完成；调用方保持scope串行所有权。
公共只读入口保留导出，避免CLI/HTTP调用方依赖新的内部文件布局。
"""
import json
from .storage import encode, now
from .request_stats import request_stats
from .request_artifacts import body, verify
from .request_query import authorize, view


def record(app, session, args, operation):
    phase = args["phase"]
    with app.db.transaction(read_only=True) as c:
        if not c.execute(
            'SELECT 1 FROM epoch_personas WHERE session_id=? UNION SELECT 1 FROM '
            'extraction_tasks WHERE child_session=?',
            (session, session),
        ).fetchone():
            raise PermissionError("unbound_observation")
        prior = c.execute(
            "SELECT * FROM model_requests WHERE id=?", (operation,)
        ).fetchone()
        previous = c.execute(
            "SELECT * FROM model_requests WHERE session_id=? ORDER BY rowid DESC LIMIT 1",
            (session,),
        ).fetchone()
    if phase == "prepared":
        raw = body(app, args["hash"])
        if len(raw.encode()) != args["bytes"]:
            raise ValueError("request_body_size_mismatch")
        stats = request_stats(
            json.loads(raw),
            json.loads(body(app, previous["body_hash"]))
            if previous
            and json.loads(previous["metadata_json"]).get("route") == args.get("route")
            else None,
        )
        metadata = {
            k: args[k] for k in ("model", "route", "budgets", "start_seq") if k in args
        }
        with app.db.transaction() as c:
            if prior:
                if prior["session_id"] != session or prior["body_hash"] != args["hash"]:
                    raise ValueError("request_id_conflict")
                return {"recorded": True}
            if args.get("current_tokens") is not None:
                surface = dict(
                    measurement=dict(totalTokens=args["current_tokens"]),
                    media=dict(count=args["media_count"], bytes=args["media_bytes"]),
                    estimated_request_bytes=args["bytes"],
                    request_bytes_actual=True,
                    boundary=args["start_seq"],
                    budgets=args["budgets"],
                )
                c.execute(
                    'INSERT INTO observation_surfaces VALUES(?,?,?) ON CONFLICT(session_id) DO '
                    'UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at',
                    (session, encode(surface), now()),
                )
            c.execute(
                "INSERT INTO model_requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    operation,
                    session,
                    args.get("turn"),
                    args.get("step"),
                    args["attempt"],
                    args["hash"],
                    args["bytes"],
                    "prepared",
                    encode(metadata),
                    "{}",
                    encode(stats),
                    now(),
                    now(),
                ),
            )
    else:
        if not prior or prior["session_id"] != session:
            raise PermissionError("request_not_bound")
        if prior["status"] in ("complete", "uncertain", "failed"):
            return {"recorded": True}
        data = json.loads(prior["output_json"])
        if phase == "sending":
            status = "sending"
        elif phase == "end":
            if "output_append" in args:
                data["output"] = append_output(data.get("output", ""), args)
            data.update(
                {
                    k: args[k]
                    for k in (
                        "output",
                        "usage",
                        "end_seq",
                        "streaming",
                        "finish_reason",
                    )
                    if k in args
                }
            )
            status = (
                "sending"
                if args.get("streaming")
                else "complete"
                if args.get("completed")
                else "uncertain"
            )
        else:
            raise ValueError("invalid_request_phase")
        with app.db.transaction() as c:
            c.execute(
                "UPDATE model_requests SET status=?,output_json=?,updated_at=? WHERE id=?",
                (status, encode(data), now(), operation),
            )
    return {"recorded": True}


def synchronize(app, session, args):
    with app.db.transaction() as c:
        if not c.execute(
            'SELECT 1 FROM epoch_personas WHERE session_id=? UNION SELECT 1 FROM '
            'extraction_tasks WHERE child_session=?',
            (session, session),
        ).fetchone():
            raise PermissionError("unbound_observation")
        for item in args.get("events", []):
            c.execute(
                "INSERT OR IGNORE INTO observation_events VALUES(?,?,?,?,?,?,?)",
                (
                    session,
                    item["seq"],
                    item["type"],
                    item.get("turn"),
                    item.get("step"),
                    item.get("call_id"),
                    item.get("time"),
                ),
            )
        if "surface" in args:
            c.execute(
                'INSERT INTO observation_surfaces VALUES(?,?,?) ON CONFLICT(session_id) DO '
                'UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at',
                (session, encode(args["surface"]), now()),
            )
    return {"recorded": True}


def append_output(old, args):
    """UTF16 offset与JS一致；重送仅核对已收内容，缺口/冲突不能静默补齐。

    原图恢复及文本分块在TS完成，此处不替换非法代理项或重编码正文。
    """
    offset = len(old.encode("utf-16-le")) // 2
    if args["output_offset"] == offset:
        return old + args["output_append"]
    elif args["output_offset"] > offset:
        raise ValueError("output_increment_gap")
    elif old.encode("utf-16-le")[
        args["output_offset"] * 2 : args["output_offset"] * 2
        + len(args["output_append"].encode("utf-16-le"))
    ] != args["output_append"].encode("utf-16-le"):
        raise ValueError("output_increment_conflict")
    return old
