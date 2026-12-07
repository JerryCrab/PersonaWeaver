"""精确wire制品的受限读取与完整性核验；不创建Application或执行任务。"""
import gzip
import hashlib
import re


def body(app, digest):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("invalid_request_hash")
    path = app.root / "requests" / digest[:2] / (digest + ".json.gz")
    with gzip.open(path, "rb") as f:
        raw = f.read(48 * 1024 * 1024 + 1)
    if len(raw) > 48 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("request_artifact_integrity")
    return raw.decode("utf8")


def verify(root):
    """离线/在线只读完整性检查，不创建本体、agent或重放工具。"""
    from pathlib import Path
    from types import SimpleNamespace
    import sqlite3

    app = SimpleNamespace(root=Path(root).resolve())
    valid = invalid = 0
    with sqlite3.connect(f'file:{app.root / "memory.sqlite"}?mode=ro', uri=True) as c:
        for (digest,) in c.execute("SELECT DISTINCT body_hash FROM model_requests"):
            try:
                body(app, digest)
                valid += 1
            except (ValueError, OSError):
                invalid += 1
    return dict(
        valid=valid,
        invalid=invalid,
        execution="none",
        status="verified" if not invalid else "corrupt_or_missing",
    )
