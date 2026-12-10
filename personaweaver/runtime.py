"""独立本体装配与生命周期，进程锁保证单写入责任。"""
import asyncio
import concurrent.futures
import fcntl
import json
import logging
import os
from pathlib import Path
import secrets
import threading
from .config import ConfigService
from .storage import Database, encode, fingerprint, now, Conflict
from .control import ControlRepository
from .memory import MemoryRepository
from .dsh import DshManager
from .domain import DomainServer
from .budgets import error_code
from .host import HostServer
from ..adapters.napcat.client import NapCatClient


class Application:
    """本体资源所有者：state/scope锁、工人、事件循环与dsh统一关闭。

    子模块借用服务/事务，不自行释放共享资源；网络调用不得持有SQLite事务。
    """

    def __init__(self, data_dir, node="node"):
        self.root = Path(data_dir).resolve()
        from .cards import load_decks
        self.decks = load_decks(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.lock_file = open(self.root / "writer.lock", "a+")
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock_file.close()
            raise RuntimeError("data_directory_in_use")
        self.config = ConfigService(self.root / "config.json")
        self.db = Database(self.root / "memory.sqlite")
        with self.db.transaction() as c:c.execute("UPDATE media_cleanup SET error='' WHERE status='pending'")
        from .prompts import Prompts

        self.prompts = Prompts(self.db)
        from .persona import Personas

        self.personas = Personas(self.db, self.prompts)
        self.personas.import_legacy(self.config.legacy_persona)
        self.config.finalize_persona_import()
        self.control, self.memory = ControlRepository(self.db), MemoryRepository(
            self.db
        )
        self.control.recover()
        from .recall import Recall

        self.recall = Recall(self)
        from .jobs import Jobs

        self.jobs = Jobs(self)
        from .rotation import Rotations

        self.rotations = Rotations(self)
        self.control.capacity = self.config.get()["rotation"]["queue_capacity"]
        with self.db.transaction() as c:
            c.execute(
                "UPDATE runtime_diagnostics SET status='uncertain',"
                "error_code='process_interrupted' WHERE status='running'"
            )
            c.execute(
                "UPDATE request_metrics SET status='uncertain' WHERE status='running'"
            )
            c.execute(
                "UPDATE model_requests SET status='uncertain',updated_at=? WHERE status='sending'",
                (now(),),
            )
        from .config_switch import finish

        finish(self)
        self.node, self.dsh, self.domain, self.web = node, None, None, None
        self.napcat, self.host, self.network_tasks = None, None, []
        self.connection_application = {"status": "not_applied"}
        self.model_validation = {"status": "not_checked"}
        self.loop = asyncio.new_event_loop()
        self.network = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.network.start()
        self.stopped = threading.Event()
        self.pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="pw-scope"
        )
        self.active, self.opened = {}, set()
        self.job_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="pw-extract"
        )
        self.job_active = {}
        self.state_lock = threading.RLock()
        self.scheduler = threading.Thread(target=self._schedule, daemon=True)
        self.scheduler.start()

    def start(self):
        from .admin import AdminService
        from ..adapters.web.auth import AuthService
        from ..infrastructure.persistence.admin_repository import AdminRepository
        from ..adapters.web.server import WebServer

        self.admin = AdminService(self)
        self.auth = AuthService(AdminRepository(self.db), self.config.get)
        self.web = WebServer(self.admin, self.auth, self.config.get()["web"])
        self.web.start()
        try:
            self.apply_connections()
        except Exception:
            logging.getLogger("PersonaWeaver").warning(
                "platform configuration apply failed; admin remains available"
            )

    def apply_connections(self):
        async def update():
            if self.napcat:
                await self.napcat.close()
            if self.host:
                await self.host.close()
            for task in self.network_tasks:
                task.cancel()
            await asyncio.gather(*self.network_tasks, return_exceptions=True)
            self.network_tasks = []
            self.napcat = self.host = None
            config = self.config.get()
            if config["napcat"]["enabled"]:
                item = config["napcat"]
                self.napcat = NapCatClient(
                    item,
                    os.environ.get(item["token_env"], ""),
                    self.accept,
                    max_size=self.config.get()["transport"]["ws_max_bytes"],
                )
                self.network_tasks.append(asyncio.create_task(self.napcat.run()))
            if config["bridge"]["enabled"]:
                item = config["bridge"]
                self.host = HostServer(
                    item["port"],
                    os.environ.get(item["token_env"], ""),
                    self.accept,
                    self.host_policy,
                    max_size=self.config.get()["transport"]["ws_max_bytes"],
                )
                await self.host.start()

        try:
            result = asyncio.run_coroutine_threadsafe(update(), self.loop).result(20)
            self.connection_application = {
                "status": "applied",
                "notice": "连接任务已应用；在线与鉴权另看平台状态",
            }
            return result
        except Exception:
            self.connection_application = {
                "status": "failed",
                "error": "platform_configuration_apply_failed",
                "recovery": "检查环境变量/端口后重连，配置已保存",
            }
            raise

    def host_policy(self, bot):
        if not self.config.get()["enabled"]:
            return []
        with self.db.transaction(read_only=True) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT scope_type,scope_id,silent FROM scopes WHERE bot_id=? AND adapter='olivos' AND enabled=1",
                    (bot,),
                )
            ]

    def refresh_host_policy(self):
        if self.host:
            asyncio.run_coroutine_threadsafe(
                self.host.refresh_policy(), self.loop
            ).result(5)

    def _ensure_dsh(self):
        with self.state_lock:
            with self.db.transaction(read_only=True) as c:
                from .context_head import CONTEXT_VERSION

                if c.execute(
                    'SELECT 1 FROM epoch_personas e LEFT JOIN context_contracts c ON '
                    'c.session_id=e.session_id WHERE c.version IS NULL OR c.version!=? LIMIT 1',
                    (CONTEXT_VERSION,),
                ).fetchone():
                    raise ValueError("v401_offline_upgrade_required")
            if self.dsh and self.dsh.process.poll() is None:
                return self.dsh
            if self.dsh:
                self.dsh.close()
                self.opened.clear()
            if not self.domain:
                token = secrets.token_urlsafe(32)
                self.domain = DomainServer(self.tool, token)
            self.dsh = DshManager(
                self.node,
                self.config.path,
                self.root / "dsh",
                self.domain.url,
                self.domain.token,
                settle=self.domain.settle,
                catalog=self.decks,
            )
            return self.dsh

    def accept(self, message, adapter):
        if self.stopped.is_set() or not self.config.get()["enabled"]:
            raise PermissionError("service_paused")
        current_bot = self.config.get()["napcat"]["bot_id"]
        if current_bot and str(message["bot_id"]) != current_bot:
            raise PermissionError("inactive_bot")
        self.control.capacity = self.config.get()["rotation"]["queue_capacity"]
        previous = self.control.preflight(message, adapter)
        if previous is not None:
            return previous
        # 隐私说明是唯一确定性入口；不进入模型或旧命令解析。
        if message.get("text", "").strip() == ".ai privacy":
            from .control import identity

            scope = self.control.scope(
                identity(message["bot_id"], message["scope_type"], message["scope_id"])
            )
            if not scope["enabled"] or scope["adapter"] != adapter:
                raise PermissionError("privacy_scope")
            operation = "privacy:" + fingerprint(
                [scope["scope"], message["message_id"]]
            )
            args = {
                "text": "本群消息可能发送至配置的模型服务，并保存在本地会话及记忆中。记忆不保存逐条来源关系；本版本后台仅支持记忆只读查看和导出，不提供手动记忆删除或个人数据擦除。上下文重置保留记忆、观察消息、离线历史及备份。请联系管理员了解数据保留政策。"
            }
            return self.send(scope["session_id"], args, operation)
        from .media import prepare

        prepared = prepare(message, self.config.get()["media"])
        if self.stopped.is_set() or not self.config.get()["enabled"]:
            raise PermissionError("service_paused")
        return self.control.accept(prepared, adapter)

    def collect_media(self):
        with self.db.transaction(read_only=True) as c:
            sessions=[r[0] for r in c.execute("SELECT session_id FROM media_cleanup WHERE status='pending'")]
        for session in sessions:
            with self.db.transaction(read_only=True) as c:
                if c.execute("SELECT 1 FROM scopes WHERE session_id=? UNION SELECT 1 FROM jobs WHERE session_id=? AND status IN ('queued','running')",(session,session)).fetchone():continue
            try:
                from .media_status import status as media_status
                registered=any(s['session_id']==session for s in media_status(self)['sessions'])
                if not registered:
                    with self.db.transaction() as c:c.execute("UPDATE media_cleanup SET status='complete',error='' WHERE session_id=?",(session,))
                    continue
                with self.db.transaction(read_only=True) as c:
                    env=c.execute('SELECT environment_json FROM context_contracts WHERE session_id=?',(session,)).fetchone()
                    if not env:raise Conflict('media_successor_required')
                    env=json.loads(env[0])
                    successor=c.execute('SELECT session_id FROM scopes WHERE bot_id=? AND scope_type=? AND scope_id=?',(env['bot_id'],env['scope_type'],env['scope_id'])).fetchone()
                    if not successor:raise Conflict('media_successor_required')
                dsh=self._ensure_dsh()
                if successor[0] not in self.opened:
                    exists=any(successor[0] in str(p) for p in (self.root/'dsh'/'sessions').rglob('*'))
                    dsh.request('open',session=successor[0],resume=exists);self.opened.add(successor[0])
                if session not in self.opened:
                    dsh.request('open',session=session,resume=True);self.opened.add(session)
                dsh.request('release_media',session=session)
                self.opened.discard(session)
                with self.db.transaction() as c:c.execute("UPDATE media_cleanup SET status='complete',error='' WHERE session_id=?",(session,))
            except Exception:
                with self.db.transaction() as c:c.execute("UPDATE media_cleanup SET error='media_cleanup_retry_required' WHERE session_id=?",(session,))

    def _schedule(self):
        while not self.stopped.wait(0.2):
            if not self.config.get()["enabled"]:
                continue
            with self.state_lock:
                if not self.config.get()["enabled"]:
                    continue
                self.job_active = {
                    k: f for k, f in self.job_active.items() if not f.done()
                }
                with self.db.transaction(read_only=True) as c:
                    queued_jobs = c.execute(
                        'SELECT j.operation_id,j.scope FROM jobs j JOIN scopes s ON s.scope=j.scope '
                        "WHERE j.status='queued' AND s.enabled=1 AND s.scope NOT IN (SELECT scope FROM "
                        "rotations WHERE status IN ('ready','preparing','failed')) AND s.session_id NOT "
                        'IN (SELECT session_id FROM epoch_blocks) ORDER BY j.rowid'
                    ).fetchall()
                for job in queued_jobs:
                    if job["scope"] not in self.job_active and len(self.job_active) < 2:
                        self.job_active[job["scope"]] = self.job_pool.submit(
                            self.jobs.run, job["operation_id"]
                        )
                self.active = {k: f for k, f in self.active.items() if not f.done()}
                if len(self.active) >= 4:
                    continue
                with self.db.transaction(read_only=True) as c:
                    rows = c.execute(
                        'SELECT i.scope FROM inputs i JOIN scopes s ON s.scope=i.scope WHERE '
                        "i.status='queued' AND s.enabled=1 AND s.session_id NOT IN (SELECT session_id "
                        'FROM epoch_blocks) AND s.scope NOT IN (SELECT scope FROM scope_pressure WHERE '
                        "status='blocked') AND s.scope NOT IN (SELECT scope FROM rotations WHERE status "
                        "IN ('ready','preparing','failed')) GROUP BY i.scope ORDER BY min(i.seq) LIMIT "
                        '100'
                    ).fetchall()
                with self.db.transaction(read_only=True) as c:
                    rotations = c.execute(
                        "SELECT job_id,scope FROM rotations WHERE status IN ('ready','preparing')"
                    ).fetchall()
                if not self.active and not self.job_active:
                    with self.db.transaction(read_only=True) as c:
                        cleanup=c.execute("SELECT 1 FROM media_cleanup WHERE status='pending' AND error='' LIMIT 1").fetchone()
                    if cleanup:self.active['media-cleanup']=self.pool.submit(self.collect_media)
                for task in rotations:
                    if (
                        task["scope"] not in self.active
                        and task["scope"] not in self.job_active
                        and len(self.active) < 4
                    ):
                        self.active[task["scope"]] = self.pool.submit(
                            self.rotations.run, task["job_id"]
                        )
                for row in rows:
                    if row[0] not in self.active and len(self.active) < 4:
                        self.active[row[0]] = self.pool.submit(self._drain, row[0])
                with self.db.transaction(read_only=True) as c:
                    epochs = c.execute(
                        'SELECT s.scope,s.session_id,e.last_recall_time,e.cursor FROM scopes s JOIN '
                        'recall_epochs e ON e.session_id=s.session_id\n                      WHERE '
                        's.enabled=1 AND (e.cursor < coalesce((SELECT max(m.seq) FROM memory_changes m '
                        'WHERE m.bot_id=s.bot_id AND m.scope_type=s.scope_type AND '
                        'm.scope_id=s.scope_id),0)\n                      OR EXISTS(SELECT 1 FROM '
                        "recall_batches b WHERE b.session_id=s.session_id AND b.status='planned'))"
                    ).fetchall()
                    interval = self.config.get()["recall"]["interval_seconds"]
                    if interval:
                        import time

                        epochs += c.execute(
                            'SELECT s.scope,s.session_id FROM scopes s JOIN recall_epochs e ON '
                            'e.session_id=s.session_id WHERE s.enabled=1 AND e.last_recall_time<?',
                            (time.time() - interval,),
                        ).fetchall()
                with self.db.transaction(read_only=True) as c:
                    epochs += c.execute(
                        'SELECT DISTINCT s.scope,s.session_id FROM scopes s JOIN jobs j ON '
                        'j.session_id=s.session_id JOIN extraction_tasks t ON t.job_id=j.operation_id '
                        "WHERE s.enabled=1 AND j.status IN ('complete','failed','interrupted') AND "
                        "t.notification='pending'"
                    ).fetchall()
                for row in epochs:
                    with self.db.transaction(read_only=True) as c:
                        failure = c.execute(
                            "SELECT * FROM recall_failures WHERE session_id=?",
                            (row["session_id"],),
                        ).fetchone()
                    import time

                    if failure and (
                        failure["attempts"] >= 3 or failure["retry_at"] > time.time()
                    ):
                        continue
                    if row["scope"] not in self.active and len(self.active) < 4:
                        self.active[row["scope"]] = self.pool.submit(
                            self._refresh, row["session_id"]
                        )
                with self.db.transaction(read_only=True) as c:
                    retirements = c.execute(
                        "SELECT * FROM retirement_operations WHERE status='queued' ORDER BY rowid LIMIT 100"
                    ).fetchall()
                for task in retirements:
                    if task["scope"] not in self.active and len(self.active) < 4:
                        self.active[task["scope"]] = self.pool.submit(
                            self.retire_memory,
                            task["scope"],
                            task["operation_id"],
                            task["target_seq"],
                            task["memory_id"],
                        )

    def _refresh(self, session):
        from .epoch_contract import blocked, record

        with self.db.transaction(read_only=True) as c:
            if c.execute(
                "SELECT 1 FROM rotations WHERE old_session=? AND status IN ('preparing','failed','complete')",
                (session,),
            ).fetchone():
                return
        if blocked(self, session):
            return
        try:
            dsh = self._ensure_dsh()
            if session not in self.opened:
                dsh.request("open", session=session, resume=True)
                self.opened.add(session)
            self.recall.synchronize(dsh, session, timer=True)
            self.jobs.notify(session)
        except Exception as error:
            record(self, session, error)
            import time

            with self.db.transaction() as c:
                c.execute(
                    "INSERT INTO recall_failures VALUES(?,1,?,'uncertain_reconcile_required') ON "
                    'CONFLICT(session_id) DO UPDATE SET attempts=attempts+1,'
                    'retry_at=excluded.retry_at',
                    (session, time.time() + 30),
                )
            logging.getLogger("PersonaWeaver").warning(
                "recall refresh interrupted: %s", type(error).__name__
            )

    def _drain(self, key):
        from .epoch_contract import blocked, record, ERROR

        if blocked(self, self.control.scope(key)["session_id"]):
            return
        item = self.control.claim(key)
        if not item:
            return
        try:
            scope = self.control.scope(key)
            session = scope["session_id"]
            dsh = self._ensure_dsh()
            if session not in self.opened:
                # 持久 open 标记仅在 dsh flush 后提交；不确定创建使用磁盘检测恢复。
                session_dir = self.root / "dsh" / "sessions"
                resume = session_dir.exists() and any(
                    session in str(p) for p in session_dir.rglob("*")
                )
                dsh.request("open", session=session, resume=resume)
                with self.state_lock:
                    self.opened.add(session)
            self.recall.synchronize(
                dsh, session, item["seq"], json.loads(item["payload"])
            )
            with self.db.transaction(read_only=True) as c:
                continuation = c.execute(
                    "SELECT 1 FROM input_continuations WHERE input_seq=?",
                    (item["seq"],),
                ).fetchone()
            metrics = dsh.request("context", session=session, metadata_only=True)
            # 已接纳内容已在尾部中，续接不能再次计入原图/正文。
            incoming = (
                {"continuation": item["seq"]}
                if continuation
                else json.loads(item["payload"])
            )
            pressure = self.rotations.pressure(scope, metrics, incoming)
            if pressure:
                if pressure != "single_input_too_large":
                    self._pause_budget(item, session, bool(continuation))
                else:
                    with self.db.transaction() as c:
                        c.execute(
                            "UPDATE inputs SET status='failed',error='single_input_too_large' WHERE seq=?",
                            (item["seq"],),
                        )
                        c.execute(
                            "UPDATE scope_pressure SET status='normal',reason='single_input_too_large' WHERE scope=?",
                            (key,),
                        )
                        c.execute(
                            "UPDATE obligations SET status='unsatisfied' WHERE scope=? AND message_id=? AND status='pending'",
                            (key, item["message_id"]),
                        )
                return
            policy = "forbid" if scope["silent"] else item["policy"]
            from .diagnostics import request

            result = request(
                self,
                dsh,
                "continue" if continuation else "prompt",
                session,
                item["seq"],
                policy=policy,
                instruction=self.prompts.freeze("input:" + str(item["seq"]))[
                    "continuation"
                ],
                seq=item["seq"],
                data=json.loads(item["payload"]),
            )
            if result.get("status") == "budget_paused":
                if result.get('single_input'):
                    self.control.finish(item['seq'],'failed','single_input_too_large')
                    with self.db.transaction() as c:
                        c.execute("UPDATE obligations SET status='unsatisfied' WHERE scope=? AND message_id=? AND status='pending'",(key,item['message_id']))
                        c.execute("UPDATE scope_pressure SET status='normal',reason='single_input_too_large' WHERE scope=?",(key,))
                    return
                self._pause_budget(
                    item, session, result["admitted"] or bool(continuation)
                )
                return
            if policy == "require":
                with self.db.transaction() as c:
                    obligation = c.execute(
                        "SELECT * FROM obligations WHERE scope=? AND message_id=?",
                        (key, item["message_id"]),
                    ).fetchone()
                    remind = (
                        obligation
                        and obligation["status"] == "pending"
                        and obligation["reminders"] < 1
                    )
                    if remind:
                        c.execute(
                            "UPDATE obligations SET reminders=reminders+1 WHERE scope=? AND message_id=?",
                            (key, item["message_id"]),
                        )
                        reminder = self.prompts.freeze(
                            "reminder:" + str(item["seq"]), c
                        )["reminder"]
                if remind:
                    result = request(
                        self,
                        dsh,
                        "remind",
                        session,
                        item["seq"],
                        policy=policy,
                        instruction=reminder,
                        ids=[item["message_id"]],
                    )
                    if result.get("status") == "budget_paused":
                        # 原 group turn 已执行；即使提醒本身未接纳也只能续接，不能重放输入。
                        self._pause_budget(item, session, True)
                        return
                with self.db.transaction() as c:
                    c.execute(
                        "UPDATE obligations SET status='unsatisfied' WHERE scope=? AND message_id=? AND status='pending'",
                        (key, item["message_id"]),
                    )
            self.control.finish(item["seq"], "complete")
            with self.db.transaction() as c:
                c.execute(
                    "DELETE FROM input_continuations WHERE input_seq=?", (item["seq"],)
                )
            self.rotations.pressure(
                scope, dsh.request("context", session=session, metadata_only=True)
            )
        except Exception as error:
            self.control.finish(
                item["seq"],
                "failed" if record(self, session, error) else "uncertain",
                ERROR if str(error) == ERROR else error_code(error),
            )
            with self.db.transaction() as c:
                c.execute(
                    "UPDATE obligations SET status='unsatisfied' WHERE scope=? AND message_id=? AND status='pending'",
                    (key, item["message_id"]),
                )
            logging.getLogger("PersonaWeaver").warning(
                "scope processing interrupted: %s", type(error).__name__
            )

    def _pause_budget(self, item, session, admitted):
        # 先持久受理恢复任务，再提交可重排队标记；两者之间崩溃仍是running→uncertain，
        # 不留下“queued+blocked但没有恢复任务”的永久自动等待窗口。
        no_snapshot = False
        try:
            self.rotations.trigger(session)
        except ValueError:
            no_snapshot = True
        with self.db.transaction() as c:
            if admitted:
                c.execute(
                    "INSERT OR REPLACE INTO input_continuations VALUES(?,?,?)",
                    (
                        item["seq"],
                        session,
                        "manual_reset_required" if no_snapshot else "waiting",
                    ),
                )
            status = "uncertain" if no_snapshot else "queued"
            reason = (
                "budget_no_snapshot_manual_reset"
                if no_snapshot
                else "hard_watermark_continuation"
                if admitted
                else "hard_watermark_unadmitted"
            )
            c.execute(
                "UPDATE inputs SET status=?,error=? WHERE seq=?",
                (status, reason, item["seq"]),
            )
            c.execute(
                "UPDATE scope_pressure SET status='blocked',reason=? WHERE scope=?",
                (
                    "budget_no_snapshot_manual_reset"
                    if no_snapshot
                    else "step_hard_watermark",
                    item["scope"],
                ),
            )

    def send(self, session, args, operation):
        from .sending import send

        return send(self, session, args, operation)

    def _send_one(self, session, args, operation):
        if self.stopped.is_set() or not self.config.get()["enabled"]:
            raise PermissionError("service_paused")
        scope, fresh = self.control.prepare_delivery(
            session, operation, args, memory_guard=not operation.startswith("privacy:")
        )
        # pending/unknown已可能到达平台；重复operation只读账本，不再次发送。
        if not fresh:
            with self.db.transaction(read_only=True) as c:
                receipt = c.execute(
                    "SELECT result_json FROM delivery_receipts WHERE operation_id=?",
                    (operation,),
                ).fetchone()
            if receipt:
                return dict(json.loads(receipt[0]), delivery_id=operation)
            return {
                "status": "unknown"
                if scope["status"] == "pending"
                else scope["status"],
                "delivery_id": operation,
                "message_id": scope["platform_message_id"],
            }
        adapter = (
            self.napcat
            if scope["adapter"] == "napcat"
            else self.host
            if scope["adapter"] == "olivos"
            else None
        )
        result = {"status": "failed"}
        # prepare已提交；平台网络等待在事务外，超时仍按unknown结算。
        if adapter:
            try:
                result = asyncio.run_coroutine_threadsafe(
                    adapter.send(scope, args, operation), self.loop
                ).result(15)
            except (TimeoutError, OSError):
                result = {"status": "unknown"}
        return self.control.settle_delivery(operation, result)

    def tool(self, session, method, args, operation):
        if method == "observation_sync":
            from .request_evidence import synchronize

            return synchronize(self, session, args)
        if method == "request_evidence":
            from .request_evidence import record

            return record(self, session, args, operation)
        with self.db.transaction(read_only=True) as c:
            row = c.execute(
                "SELECT * FROM scopes WHERE session_id=?", (session,)
            ).fetchone()
        if method == "epoch_persona":
            with self.db.transaction(read_only=True) as c:
                frozen = c.execute(
                    "SELECT * FROM epoch_personas WHERE session_id=?", (session,)
                ).fetchone()
            if frozen:
                with self.db.transaction(read_only=True) as c:
                    bound = c.execute(
                        "SELECT texts_json FROM prompt_bindings WHERE owner=?",
                        ("epoch:" + session,),
                    ).fetchone()
                    return dict(
                        frozen,
                        extraction_notice=json.loads(bound[0]).get(
                            "context_extract_notice", ""
                        )
                        if bound
                        else "",
                    )
        from .memory_contract import WRITE_TOOLS
        from .write_errors import WriteDenied

        if row and method == "epoch_persona":
            return self.personas.freeze(session, row["bot_id"])
        if row and method == "apply_persona_evolution":raise PermissionError("evolution_child_only")
        if row and method in WRITE_TOOLS:
            raise WriteDenied(method, "main", None, "main_session_cannot_write")
        if not row:
            return self.jobs.tool(session, method, args, operation)
        if not row["enabled"]:
            raise PermissionError("unbound_session")
        scope = (row["bot_id"], row["scope_type"], row["scope_id"])
        if method == "job_boundary":
            return self.jobs.boundary(session, args)
        if method == "recall_commit":
            with self.db.transaction(read_only=True) as c:
                plan = c.execute(
                    "SELECT plan_json FROM recall_batches WHERE operation_id=? AND session_id=?",
                    (args["operation"], session),
                ).fetchone()
            if not plan:
                raise ValueError("unknown_recall_plan")
            self.recall.commit(json.loads(plan[0]), args)
            return {"committed": True}
        if method == "recall_observe":
            return self.recall.observe(session, args, operation)
        if method == "recall_check":
            return self.recall.check(session)
        if method == "send_group_message":
            return self.send(session, args, operation)
        if method == 'read_image':
            if set(args)!={'image_id'} or not isinstance(args['image_id'],str) or not args['image_id'].startswith('img_'):raise ValueError('invalid_image_id')
            return {'authorized':True}
        if method == 'draw_cards':
            from .cards import draw
            return draw(self.db,session,args,operation,catalog=self.decks)
        if method == "read_memory":
            from .recall import validate_read, search
            validate_read(args)
            if 'query' in args:
                with self.db.transaction() as c:return search(c,scope,args)
            if args.get("id"):
                from .jobs import read_detail

                result = read_detail(
                    self,
                    scope,
                    args["kind"],
                    args["id"],
                    self.prompts.freeze("tool:" + operation),
                )
                from .context_payloads import tool_result

                with self.db.transaction(read_only=True) as c:
                    return tool_result(c, session, method, args, result)
            from .jobs import summaries

            result = summaries(self, scope, args["kind"], args.get("offset", 0))
            from .context_payloads import tool_result

            with self.db.transaction(read_only=True) as c:
                return tool_result(c, session, method, args, result)
        if method == "request_memory_update":
            return self.jobs.request(session, args, operation)
        raise PermissionError("tool_role_denied")

    def queue_retirement(self, key, operation, target, memory):
        scope = self.control.scope(key)
        if type(target) is not int or target < 0 or not operation or not memory:
            raise ValueError("invalid_retirement")
        with self.db.transaction() as c:
            prior = c.execute(
                "SELECT * FROM retirement_operations WHERE operation_id=?", (operation,)
            ).fetchone()
            if prior:
                if (prior["scope"], prior["target_seq"], prior["memory_id"]) != (
                    key,
                    target,
                    memory,
                ):
                    raise Conflict("retirement_operation_conflict")
                return dict(prior)
            c.execute(
                "INSERT INTO retirement_operations VALUES(?,?,?,?,?,?,?)",
                (operation, key, scope["session_id"], target, memory, "queued", ""),
            )
        return {"operation_id": operation, "status": "queued"}

    def cancel_retirement(self, operation):
        with self.db.transaction() as c:
            row = c.execute(
                "SELECT * FROM retirement_operations WHERE operation_id=?", (operation,)
            ).fetchone()
            if not row:
                raise ValueError("unknown_retirement")
            if row["status"] == "queued":
                c.execute(
                    "UPDATE retirement_operations SET status='cancelled' WHERE operation_id=?",
                    (operation,),
                )
                return {"status": "cancelled"}
        if row["status"] == "running" and self.dsh:
            self.dsh.request("cancel", session=row["session_id"], timeout=5)
        return {"status": "verify_operation", "operation_id": operation}

    def retire_memory(self, key, operation, target, memory):
        scope = self.control.scope(key)
        with self.db.transaction() as c:
            prior = c.execute(
                "SELECT * FROM retirement_operations WHERE operation_id=?", (operation,)
            ).fetchone()
            if prior:
                if (prior["scope"], prior["target_seq"], prior["memory_id"]) != (
                    key,
                    target,
                    memory,
                ):
                    raise Conflict("retirement_operation_conflict")
                if prior["status"] in ("complete", "cancelled"):
                    return dict(prior)
            else:
                c.execute(
                    "INSERT INTO retirement_operations VALUES(?,?,?,?,?,?,?)",
                    (operation, key, scope["session_id"], target, memory, "queued", ""),
                )
        # 先持久认领，再初始化 dsh；初始化错误不能留在 queued 被无限调度。
        with self.db.transaction() as c:
            changed = c.execute(
                "UPDATE retirement_operations SET status='running' WHERE operation_id=? AND status='queued'",
                (operation,),
            ).rowcount
            if not changed:
                return dict(
                    c.execute(
                        "SELECT * FROM retirement_operations WHERE operation_id=?",
                        (operation,),
                    ).fetchone()
                )
        dispatched = False
        try:
            if prior and prior["session_id"] != scope["session_id"]:
                raise ValueError("stale_retirement_session")
            dsh = self._ensure_dsh()
            if scope["session_id"] not in self.opened:
                dsh.request("open", session=scope["session_id"], resume=True)
                self.opened.add(scope["session_id"])
            dispatched = True
            result = dsh.request(
                "retire",
                session=scope["session_id"],
                operation_id=operation,
                target=target,
                memory_id=memory,
            )
        except Exception:
            with self.db.transaction() as c:
                c.execute(
                    "UPDATE retirement_operations SET status=?,error=? WHERE operation_id=?",
                    (
                        "uncertain" if dispatched else "failed",
                        "verify_dsh_operation_before_retry"
                        if dispatched
                        else "retirement_initialization_failed",
                        operation,
                    ),
                )
            raise
        with self.db.transaction() as c:
            c.execute(
                "UPDATE retirement_operations SET status='complete',error='' WHERE operation_id=?",
                (operation,),
            )
            c.execute(
                "UPDATE recall_loads SET status='superseded' WHERE session_id=? AND "
                "surface_seq=? AND status='active'",
                (scope["session_id"], target),
            )
        return result

    def close(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        self.scheduler.join(2)
        if self.web:
            self.web.shutdown()
        if self.dsh:
            self.dsh.close()
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.job_pool.shutdown(wait=True, cancel_futures=True)
        if self.domain:
            self.domain.close()

        async def stop_network():
            if self.napcat:
                await self.napcat.close()
            if self.host:
                await self.host.close()
            for task in self.network_tasks:
                task.cancel()
            await asyncio.gather(*self.network_tasks, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(stop_network(), self.loop).result(20)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.network.join(2)
        self.loop.close()
        fcntl.flock(self.lock_file, fcntl.LOCK_UN)
        self.lock_file.close()
