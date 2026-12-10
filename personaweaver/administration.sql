CREATE TABLE IF NOT EXISTS configuration_switches (
 operation_id TEXT PRIMARY KEY, expected_revision TEXT NOT NULL, target_json TEXT NOT NULL,
 status TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runtime_diagnostics (
 id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, input_seq INTEGER,
 phase TEXT NOT NULL, status TEXT NOT NULL, elapsed_ms INTEGER NOT NULL,
 error_code TEXT NOT NULL, events_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recall_epochs (
 session_id TEXT PRIMARY KEY,scope TEXT NOT NULL,epoch INTEGER NOT NULL,generation INTEGER NOT NULL,cursor INTEGER NOT NULL DEFAULT 0,
 wake_count INTEGER NOT NULL DEFAULT 0, recall_count INTEGER NOT NULL DEFAULT 0,
 last_input_seq INTEGER NOT NULL DEFAULT 0, last_recall_time REAL NOT NULL DEFAULT 0,
 query TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS recall_people (session_id TEXT NOT NULL,person_id TEXT NOT NULL,PRIMARY KEY(session_id,person_id));
CREATE TABLE IF NOT EXISTS recall_batches (operation_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,plan_json TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recall_loads (
 instance TEXT PRIMARY KEY,session_id TEXT NOT NULL,memory_key TEXT NOT NULL,
 kind TEXT NOT NULL,memory_id TEXT NOT NULL,revision INTEGER NOT NULL,digest TEXT NOT NULL,
 surface_seq INTEGER NOT NULL,loaded_at_input INTEGER NOT NULL,loaded_at_wake INTEGER NOT NULL,loaded_at_token INTEGER NOT NULL,
 last_recalled_at REAL NOT NULL,status TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS recall_one_active ON recall_loads(session_id,memory_key) WHERE status='active';
CREATE TABLE IF NOT EXISTS recall_failures(session_id TEXT PRIMARY KEY,attempts INTEGER NOT NULL,retry_at REAL NOT NULL,error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS request_metrics (
 operation_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,metadata_json TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS extraction_tasks (
 job_id TEXT PRIMARY KEY REFERENCES jobs(operation_id),child_session TEXT NOT NULL UNIQUE,
 input_seq INTEGER NOT NULL,epoch INTEGER NOT NULL,deletion_generation INTEGER NOT NULL,
 snapshot_json TEXT,attempt INTEGER NOT NULL DEFAULT 0,notification TEXT NOT NULL DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS extraction_stages (
 job_id TEXT NOT NULL REFERENCES jobs(operation_id),position INTEGER NOT NULL,phase TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending',outcome TEXT,PRIMARY KEY(job_id,phase));
CREATE TABLE IF NOT EXISTS extraction_reads (
 job_id TEXT NOT NULL,kind TEXT NOT NULL,target TEXT NOT NULL,revision INTEGER NOT NULL,
 profile_generation INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(job_id,kind,target));
CREATE TABLE IF NOT EXISTS extraction_commits (
 operation_id TEXT PRIMARY KEY,job_id TEXT NOT NULL,phase TEXT NOT NULL,kind TEXT NOT NULL,target TEXT NOT NULL,
 fingerprint TEXT NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL);

-- 固定工具升级阻断按持久 session 记录；人工 reset 后新 session 自然解除。
CREATE TABLE IF NOT EXISTS epoch_blocks (session_id TEXT PRIMARY KEY, error TEXT NOT NULL);

-- 人工提取受理时固定最近完整 turn；普通处理与补提醒共用此持久边界。
CREATE TABLE IF NOT EXISTS input_turn_boundaries (
 session_id TEXT NOT NULL,input_seq INTEGER NOT NULL,cursor INTEGER NOT NULL,
 PRIMARY KEY(session_id,input_seq));

-- P4 人格只有数据库运行来源，epoch 首部冻结，不随管理员保存改写。
CREATE TABLE IF NOT EXISTS bot_personas (
 bot_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, value_json TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS persona_versions (
 bot_id TEXT NOT NULL, revision INTEGER NOT NULL, value_json TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(bot_id,revision));
CREATE TABLE IF NOT EXISTS epoch_personas (
 session_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL, revision INTEGER NOT NULL, rendered TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS persona_imports (
 operation_id TEXT PRIMARY KEY, original_text TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS rotations (
 job_id TEXT PRIMARY KEY, scope TEXT NOT NULL, old_session TEXT NOT NULL, old_epoch INTEGER NOT NULL,
 old_generation INTEGER NOT NULL, new_session TEXT NOT NULL UNIQUE,
 status TEXT NOT NULL, end_cursor INTEGER, seed_json TEXT, error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS rotation_one_pending ON rotations(scope) WHERE status NOT IN ('complete','cancelled');
CREATE TABLE IF NOT EXISTS conversation_summaries (
 job_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL, scope TEXT NOT NULL, source_session TEXT NOT NULL,
 source_epoch INTEGER NOT NULL, cursor INTEGER NOT NULL, template_version INTEGER NOT NULL,
 revision INTEGER NOT NULL, content TEXT NOT NULL, digest TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scope_pressure (
 scope TEXT PRIMARY KEY, status TEXT NOT NULL, metrics_json TEXT NOT NULL,
 reason TEXT NOT NULL, updated_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS input_continuations (input_seq INTEGER PRIMARY KEY REFERENCES inputs(seq), old_session TEXT NOT NULL, status TEXT NOT NULL);

-- P5 additive feature migration: immutable templates and operation bindings.
CREATE TABLE IF NOT EXISTS prompt_versions (
 name TEXT NOT NULL, revision INTEGER NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(name,revision));
CREATE TABLE IF NOT EXISTS prompt_bindings (
 owner TEXT PRIMARY KEY, versions_json TEXT NOT NULL, texts_json TEXT NOT NULL, created_at TEXT NOT NULL);

INSERT OR IGNORE INTO schema_meta VALUES('administration_feature','p5-prompts-history-1');

-- 移除管理目录项但保留 scope 身份及历史，不物理删除。
CREATE TABLE IF NOT EXISTS archived_scopes (scope TEXT PRIMARY KEY REFERENCES scopes(scope));

-- 只登记当前格式的冻结首部；未登记的旧运行状态必须停机显式重置，不补旧合同。
CREATE TABLE IF NOT EXISTS context_contracts (
 session_id TEXT PRIMARY KEY, version INTEGER NOT NULL, environment_json TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS model_requests (
 id TEXT PRIMARY KEY,session_id TEXT NOT NULL,turn INTEGER,step INTEGER,attempt INTEGER NOT NULL,
 body_hash TEXT NOT NULL,body_bytes INTEGER NOT NULL,status TEXT NOT NULL,
 metadata_json TEXT NOT NULL,output_json TEXT NOT NULL,stats_json TEXT NOT NULL,
 created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS model_requests_session ON model_requests(session_id);
CREATE TABLE IF NOT EXISTS observation_events(session_id TEXT NOT NULL,seq INTEGER NOT NULL,type TEXT NOT NULL,turn INTEGER,step INTEGER,call_id TEXT,time TEXT,PRIMARY KEY(session_id,seq));
CREATE TABLE IF NOT EXISTS observation_surfaces(session_id TEXT PRIMARY KEY,value_json TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS asset_imports(operation_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL);

-- V4.0.2 additive feature schema, no existing memory rows are rewritten.
CREATE TABLE IF NOT EXISTS memory_write_attempts (
 seq INTEGER PRIMARY KEY, job_id TEXT NOT NULL, phase TEXT NOT NULL,
 operation_id TEXT NOT NULL, method TEXT NOT NULL, target TEXT NOT NULL,
 error TEXT NOT NULL, resolved INTEGER NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS card_draws(operation_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,fingerprint TEXT NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS media_cleanup(session_id TEXT PRIMARY KEY,status TEXT NOT NULL,error TEXT NOT NULL);

-- V4.0.3: original persona_versions remain immutable, stable identities are additive.
CREATE TABLE IF NOT EXISTS persona_structures (
 bot_id TEXT NOT NULL, revision INTEGER NOT NULL, structure_json TEXT NOT NULL,
 source TEXT NOT NULL, parent_revision INTEGER, operations_json TEXT NOT NULL,
 job_id TEXT, created_at TEXT NOT NULL, PRIMARY KEY(bot_id,revision));
CREATE TABLE IF NOT EXISTS persona_evolutions (
 job_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL, session_id TEXT NOT NULL,
 input_revision INTEGER NOT NULL, input_json TEXT NOT NULL, cursor INTEGER,
 prompt_json TEXT NOT NULL, status TEXT NOT NULL, operation_id TEXT,
 fingerprint TEXT, proposal_json TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
INSERT OR IGNORE INTO schema_meta VALUES('v403_feature_version','1');
CREATE TABLE IF NOT EXISTS persona_import_archives(operation_id TEXT PRIMARY KEY,bot_id TEXT NOT NULL,archive_json TEXT NOT NULL,created_at TEXT NOT NULL);
