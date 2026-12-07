"""在调用方锁和只读/写事务下构造差异与CAS令牌，不持有独立锁。"""
import json
from .storage import fingerprint
from .asset_validation import GROUPS, FIELDS, validate_package


def inspect(app, package, bot, sections, c):
    target = validate_package(package, sections, app.config.get())
    parts = package["sections"]
    revisions = {}
    diff = []
    if "config" in sections:
        snapshot = app.config.snapshot()
        revisions["config"] = snapshot["revision"]
        for group in GROUPS:
            for key in FIELDS[group]:
                if snapshot["value"][group][key] != target[group][key]:
                    diff.append(
                        dict(
                            path=group + "." + key,
                            before=snapshot["value"][group][key],
                            after=target[group][key],
                            effect="暂停空闲提交；重置epoch；平台默认关闭",
                        )
                    )
    if "persona" in sections:
        from .overview import writable

        writable(app, bot)
        row = c.execute("SELECT * FROM bot_personas WHERE bot_id=?", (bot,)).fetchone()
        if not row:
            raise ValueError("explicit_existing_target_bot_required")
        revisions["persona"] = row["revision"]
        diff.append(
            dict(
                path="persona:" + bot,
                before=json.loads(row["value_json"]),
                after=parts["persona"]["value"],
                effect="新epoch；运行中head不变",
            )
        )
    if "prompts" in sections:
        revisions["prompts"] = {}
        for p in parts["prompts"]:
            row = c.execute(
                "SELECT revision,text FROM prompt_versions WHERE name=? ORDER BY revision DESC LIMIT 1",
                (p["name"],),
            ).fetchone()
            revisions["prompts"][p["name"]] = row["revision"]
            diff.append(
                dict(
                    path="prompt:" + p["name"],
                    before=row["text"],
                    after=p["text"],
                    effect="首次使用冻结；已绑定head/job不变",
                )
            )
    token = fingerprint([package, bot, sections, revisions])
    return dict(
        preview=token,
        differences=diff,
        revisions=revisions,
        target_config=target,
        notice="不导入管理员、bot/scope或账号凭据。配置导入默认暂停并关闭平台；人格必须显式映射既有bot。",
    )
