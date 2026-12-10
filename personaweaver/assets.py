"""资产导出和原子组合提交；Application仍拥有state/config锁。

数据库提交先记录配置切换意图，再在事务外完成配置文件落盘。
失败重试必须沿用同一operation及fingerprint，不能重复增加模板/人格版本。
"""
import json
import os
from .storage import Conflict, encode, fingerprint, now
from .config_switch import require_idle, require_settled, reset_scope, finish
from .asset_validation import configuration
from .asset_preview import inspect


def export(app, bot, sections):
    if not sections or set(sections) - {"config", "persona", "prompts"}:
        raise ValueError("invalid_asset_sections")
    with app.state_lock, app.config.lock, app.db.transaction(read_only=True) as c:
        require_settled(app)
        parts = {}
        if "config" in sections:
            parts["config"] = configuration(app.config.get())
        if "persona" in sections:
            row = c.execute(
                "SELECT * FROM bot_personas WHERE bot_id=?", (bot,)
            ).fetchone()
            if not row:
                raise ValueError("persona_target_missing")
            parts["persona"] = dict(
                source_bot=bot,
                revision=row["revision"],
                value=json.loads(row["value_json"]),
                structure=json.loads(c.execute("SELECT structure_json FROM persona_structures WHERE bot_id=? AND revision=?",(bot,row["revision"])).fetchone()[0]),
                history=[dict(r) for r in c.execute("SELECT * FROM persona_structures WHERE bot_id=? ORDER BY revision",(bot,))],
                archives=[json.loads(r[0]) for r in c.execute("SELECT archive_json FROM persona_import_archives WHERE bot_id=?",(bot,))],
            )
        if "prompts" in sections:
            parts["prompts"] = [
                dict(r)
                for r in c.execute(
                    "SELECT name,max(revision) AS revision,text FROM prompt_versions GROUP BY name ORDER BY name"
                )
            ]
        return dict(
            format_version=1, product_version="4.0.3", exported_at=now(), sections=parts
        )


def preview(app, body):
    with app.state_lock, app.config.lock, app.db.transaction(read_only=True) as c:
        result = inspect(app, body["package"], body.get("bot_id"), body["sections"], c)
        target = result.pop("target_config")
        result["missing_environment"] = (
            [
                target[g][k]
                for g, k in (
                    ("model", "api_key_env"),
                    ("napcat", "token_env"),
                    ("bridge", "token_env"),
                )
                if not os.environ.get(target[g][k])
            ]
            if target and "config" in body["sections"]
            else []
        )
        return result


def apply(app, body):
    operation = body["operation_id"]
    if not isinstance(operation, str) or not 1 <= len(operation) <= 100:
        raise ValueError("asset_operation_id")
    digest = fingerprint(
        {k: body.get(k) for k in ("package", "bot_id", "sections", "preview")}
    )
    with app.state_lock, app.config.lock:
        with app.db.transaction(read_only=True) as c:
            prior = c.execute(
                "SELECT * FROM asset_imports WHERE operation_id=?", (operation,)
            ).fetchone()
        if prior:
            if prior["fingerprint"] != digest:
                raise Conflict("asset_operation_conflict")
            finish(app)
            with app.db.transaction() as c:
                c.execute(
                    "UPDATE asset_imports SET status='complete' WHERE operation_id=?",
                    (operation,),
                )
            return {"status": "complete", "operation_id": operation}
        require_settled(app)
        if "config" in body["sections"]:
            require_idle(app)
            with app.db.transaction(read_only=True) as c:
                if c.execute(
                    "SELECT 1 FROM jobs WHERE status='running' LIMIT 1"
                ).fetchone():
                    raise Conflict("pending_execution_or_delivery")
            if body.get("confirm_reset") is not True:
                raise ValueError("asset_explicit_reset_required")
        with app.db.transaction() as c:
            result = inspect(
                app, body["package"], body.get("bot_id"), body["sections"], c
            )
            if result["preview"] != body["preview"]:
                raise Conflict("asset_preview_stale")
            parts = body["package"]["sections"]
            revisions = result["revisions"]
            if "prompts" in body["sections"]:
                for p in parts["prompts"]:
                    c.execute(
                        "INSERT INTO prompt_versions VALUES(?,?,?,?)",
                        (
                            p["name"],
                            revisions["prompts"][p["name"]] + 1,
                            p["text"],
                            now(),
                        ),
                    )
            if "persona" in body["sections"]:
                from .persona_history import commit
                p=parts['persona'];bot=body['bot_id']
                commit(c,bot,p['value'],revisions['persona'],source='import',restored=p.get('structure'))
                c.execute('INSERT INTO persona_import_archives VALUES(?,?,?,?)',(operation,bot,encode(p),now()))
            if "config" in body["sections"]:
                for row in c.execute("SELECT scope FROM scopes").fetchall():
                    reset_scope(c, row[0], "asset_configuration_import")
                c.execute(
                    "INSERT INTO configuration_switches VALUES(?,?,?,?,?)",
                    (
                        operation,
                        revisions["config"],
                        encode(result["target_config"]),
                        "prepared",
                        now(),
                    ),
                )
            c.execute(
                "INSERT INTO asset_imports VALUES(?,?,?,?)",
                (
                    operation,
                    digest,
                    "prepared" if "config" in body["sections"] else "complete",
                    now(),
                ),
            )
        finish(app)
        if "config" in body["sections"]:
            app.apply_connections()
            app.refresh_host_policy()
        with app.db.transaction() as c:
            c.execute(
                "UPDATE asset_imports SET status='complete' WHERE operation_id=?",
                (operation,),
            )
        return {
            "status": "complete",
            "operation_id": operation,
            "notice": result["notice"],
        }
