CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE observed_messages (
 id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL, platform_message_id TEXT,
 sender_id TEXT NOT NULL, sender_name TEXT NOT NULL DEFAULT '',
 sender_role TEXT NOT NULL DEFAULT '', segments_json TEXT NOT NULL,
 mentioned_user_ids_json TEXT NOT NULL DEFAULT '[]',
 reply_to_message_id TEXT,
 reply_to_observed_id INTEGER REFERENCES observed_messages(id) ON DELETE SET NULL,
 reply_snapshot_json TEXT,
 plain_text TEXT NOT NULL DEFAULT '', source TEXT NOT NULL,
 is_self INTEGER NOT NULL DEFAULT 0,
 received_at TEXT NOT NULL, observed_at TEXT NOT NULL
, platform_nickname TEXT, group_card TEXT);
CREATE TABLE media_assets (
 asset_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')), scope_id TEXT NOT NULL,
 platform_message_id TEXT NOT NULL, segment_index INTEGER NOT NULL, media_kind TEXT NOT NULL,
 mime_type TEXT NOT NULL, byte_size INTEGER NOT NULL, sha256 TEXT NOT NULL, storage_path TEXT NOT NULL,
 status TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, last_used_at TEXT,
 UNIQUE(bot_id,scope_type,scope_id,platform_message_id,segment_index)
);
CREATE TABLE person_memories_long_term (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL, person_id TEXT NOT NULL, display_name TEXT NOT NULL DEFAULT '',
 profile_keywords_json TEXT NOT NULL, description TEXT NOT NULL,
  first_seen_at TEXT,
 memory_updated_at TEXT NOT NULL, extractor_model TEXT NOT NULL DEFAULT '',
 extraction_status TEXT NOT NULL CHECK(extraction_status IN ('complete','partial','failed')),
 PRIMARY KEY(bot_id,scope_type,scope_id,person_id)
);
CREATE TABLE event_versions (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL, scope_id TEXT NOT NULL,
 event_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 kind TEXT NOT NULL CHECK(kind='event'), snapshot_json TEXT NOT NULL,
 created_at TEXT NOT NULL, PRIMARY KEY(bot_id,scope_type,scope_id,event_id,revision)
);
CREATE TABLE memory_index_jobs (
 job_id TEXT PRIMARY KEY NOT NULL, bot_id TEXT NOT NULL, scope_type TEXT NOT NULL,
 scope_id TEXT NOT NULL, kind TEXT NOT NULL, record_id TEXT NOT NULL,
 revision INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
 UNIQUE(bot_id,scope_type,scope_id,kind,record_id,revision)
);
CREATE TABLE person_profiles (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 person_id TEXT NOT NULL,
 display_name TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
 updated_at TEXT NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,person_id));
CREATE TABLE profile_entries (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 entry_id TEXT PRIMARY KEY NOT NULL,
 person_id TEXT NOT NULL,
 category TEXT NOT NULL CHECK(category IN ('identity','preference','communication_style','ongoing_activity','alias','preferred_address')),
 text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 160),
 basis TEXT NOT NULL CHECK(basis IN ('self_report','observation','attributed')),

 status TEXT NOT NULL CHECK(status IN ('active','disputed','superseded','revoked')),
 in_current INTEGER NOT NULL DEFAULT 1 CHECK(in_current IN (0,1)),
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 FOREIGN KEY(bot_id,scope_type,scope_id,person_id) REFERENCES person_profiles(bot_id,scope_type,scope_id,person_id) ON DELETE CASCADE,
 CHECK(category NOT IN ('alias','preferred_address') OR length(text)<=40));
CREATE TABLE knowledge_memories (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
 updated_at TEXT NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id));
CREATE TABLE knowledge_entries (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 entry_id TEXT PRIMARY KEY NOT NULL,
 category TEXT NOT NULL CHECK(category IN ('group_agreement','term_definition','capability','procedure_experience','external_claim')),
 text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 160),
 basis TEXT NOT NULL CHECK(basis IN ('agreement','definition','reported')),


 keywords_json TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','disputed','superseded','revoked')),
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 FOREIGN KEY(bot_id,scope_type,scope_id) REFERENCES knowledge_memories(bot_id,scope_type,scope_id) ON DELETE CASCADE);
CREATE TABLE memory_operations (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 operation_id TEXT PRIMARY KEY NOT NULL,
 idempotency_key TEXT NOT NULL,
 run_id TEXT NOT NULL,
 target_kind TEXT NOT NULL,
 target_id TEXT NOT NULL,
 expected_revision INTEGER NOT NULL,
 committed_revision INTEGER NOT NULL,
 op TEXT NOT NULL,
 target_ids_json TEXT NOT NULL,
 new_ids_json TEXT NOT NULL,

 reason TEXT NOT NULL,
 input_fingerprint TEXT NOT NULL,
 result TEXT NOT NULL,
 created_at TEXT NOT NULL,
 UNIQUE(bot_id,scope_type,scope_id,idempotency_key));
CREATE TABLE memory_index_terms (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 token TEXT NOT NULL,
 kind TEXT NOT NULL,
 record_id TEXT NOT NULL,
 revision INTEGER NOT NULL,
 field TEXT NOT NULL,
 normalizer_version INTEGER NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,token,kind,record_id,field,normalizer_version));
CREATE TABLE deletion_markers (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 kind TEXT NOT NULL,
 record_id TEXT NOT NULL,
 generation INTEGER NOT NULL,
 created_at TEXT NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,kind,record_id));
CREATE TABLE admin_accounts (
 username TEXT PRIMARY KEY NOT NULL,
 password_hash TEXT NOT NULL,
 salt TEXT NOT NULL,
 master_account TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
 password_revision INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE TABLE admin_sessions (
 token_hash TEXT PRIMARY KEY NOT NULL,
 username TEXT NOT NULL REFERENCES admin_accounts(username) ON DELETE CASCADE,
 csrf_hash TEXT NOT NULL,
 created_at TEXT NOT NULL,
 last_seen_at TEXT NOT NULL,
 expires_at TEXT NOT NULL,
 password_revision INTEGER NOT NULL
);
CREATE TABLE admin_actions (
 action_id TEXT PRIMARY KEY NOT NULL,
 actor TEXT NOT NULL,
 channel TEXT NOT NULL CHECK(channel IN ('web','chat','cli')),
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL,
 scope_id TEXT NOT NULL,
 action TEXT NOT NULL,
 summary_json TEXT NOT NULL,
 result TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE event_memories (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL, period_start TEXT NOT NULL, period_end TEXT NOT NULL,
 participants_json TEXT NOT NULL, keywords_json TEXT NOT NULL, summary TEXT NOT NULL,
 entries_json TEXT NOT NULL, source_message_count INTEGER NOT NULL DEFAULT 0,
 memory_status TEXT NOT NULL DEFAULT 'active' CHECK(memory_status IN ('active','deleted')),
 extractor_model TEXT NOT NULL DEFAULT '',
 extraction_status TEXT NOT NULL CHECK(extraction_status IN ('complete','partial','failed')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 event_id TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),  UNIQUE(bot_id,scope_type,scope_id,event_id)
);
CREATE INDEX idx_observed_scope_time
 ON observed_messages(bot_id,scope_type,scope_id,received_at,id);
CREATE UNIQUE INDEX idx_observed_platform_message
 ON observed_messages(bot_id,scope_type,scope_id,platform_message_id)
 WHERE platform_message_id IS NOT NULL AND platform_message_id <> '';
CREATE INDEX idx_person_memory_updated
 ON person_memories_long_term(bot_id,scope_type,scope_id,memory_updated_at DESC);
CREATE INDEX idx_person_memory_keywords
 ON person_memories_long_term(bot_id,profile_keywords_json);
CREATE INDEX idx_event_scope_time ON event_memories(bot_id,scope_type,scope_id,period_start,event_id);
CREATE TRIGGER profile_capacity_insert
          BEFORE INSERT ON profile_entries
          WHEN NEW.in_current=1 AND NEW.status IN ('active','disputed')
          BEGIN
            SELECT CASE WHEN (
              SELECT count(*) FROM profile_entries
              WHERE bot_id=NEW.bot_id AND scope_type=NEW.scope_type AND scope_id=NEW.scope_id
              AND person_id=NEW.person_id AND entry_id<>NEW.entry_id
              AND in_current=1 AND status IN ('active','disputed')
            )>=100 THEN RAISE(ABORT,'profile capacity exceeded') END;
          END;
CREATE TRIGGER profile_capacity_update
          BEFORE UPDATE ON profile_entries
          WHEN NEW.in_current=1 AND NEW.status IN ('active','disputed')
          BEGIN
            SELECT CASE WHEN (
              SELECT count(*) FROM profile_entries
              WHERE bot_id=NEW.bot_id AND scope_type=NEW.scope_type AND scope_id=NEW.scope_id
              AND person_id=NEW.person_id AND entry_id<>NEW.entry_id
              AND in_current=1 AND status IN ('active','disputed')
            )>=100 THEN RAISE(ABORT,'profile capacity exceeded') END;
          END;
CREATE UNIQUE INDEX idx_profile_preferred_address
      ON profile_entries(bot_id,scope_type,scope_id,person_id)
      WHERE category='preferred_address' AND status='active' AND in_current=1;
CREATE TABLE scopes (
 scope TEXT PRIMARY KEY, bot_id TEXT NOT NULL, platform TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')), scope_id TEXT NOT NULL,
 session_id TEXT NOT NULL UNIQUE, epoch INTEGER NOT NULL DEFAULT 1,
 generation INTEGER NOT NULL DEFAULT 1, enabled INTEGER NOT NULL DEFAULT 0,
 silent INTEGER NOT NULL DEFAULT 0, adapter TEXT NOT NULL CHECK(adapter IN ('napcat','olivos','test')),
 UNIQUE(bot_id,platform,scope_type,scope_id));
CREATE TABLE inputs (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL REFERENCES scopes(scope),
 message_id TEXT NOT NULL, payload TEXT NOT NULL, policy TEXT NOT NULL CHECK(policy IN ('auto','require','forbid')),
 status TEXT NOT NULL CHECK(status IN ('queued','running','complete','uncertain','failed')),
 error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, UNIQUE(scope,message_id));
CREATE TABLE obligations (
 scope TEXT NOT NULL REFERENCES scopes(scope), message_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','confirmed','unknown','unsatisfied','forbidden')),
 reminders INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(scope,message_id));
CREATE TABLE deliveries (
 operation_id TEXT PRIMARY KEY, scope TEXT NOT NULL REFERENCES scopes(scope),
 session_id TEXT NOT NULL, generation INTEGER NOT NULL, fingerprint TEXT NOT NULL,
 payload TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','confirmed','unknown','failed')),
 platform_message_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE jobs (
 operation_id TEXT PRIMARY KEY, scope TEXT NOT NULL REFERENCES scopes(scope),
 session_id TEXT NOT NULL, generation INTEGER NOT NULL, kind TEXT NOT NULL,
 payload TEXT NOT NULL, status TEXT NOT NULL, snapshot_cursor INTEGER, phase TEXT,
 error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE UNIQUE INDEX one_scope_writer ON jobs(scope) WHERE status='running';
CREATE TABLE memory_changes (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL, scope_type TEXT NOT NULL, scope_id TEXT NOT NULL,
 kind TEXT NOT NULL, record_id TEXT NOT NULL, revision INTEGER NOT NULL, operation_id TEXT NOT NULL UNIQUE,
 created_at TEXT NOT NULL);
CREATE TABLE control_operations (
 operation_id TEXT PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL,
 fingerprint TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE retirement_operations (
 operation_id TEXT PRIMARY KEY, scope TEXT NOT NULL REFERENCES scopes(scope),
 session_id TEXT NOT NULL, target_seq INTEGER NOT NULL, memory_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','running','complete','uncertain','cancelled','failed')),
 error TEXT NOT NULL DEFAULT '');
CREATE TABLE migration_archives (
 table_name TEXT NOT NULL, row_number INTEGER NOT NULL, payload_json TEXT NOT NULL,
 PRIMARY KEY(table_name,row_number));
-- 离线迁移审计；不参与在线记忆分类或检索。
CREATE TABLE event_migration_map (
 source_schema INTEGER NOT NULL,source_kind TEXT NOT NULL,bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL,scope_id TEXT NOT NULL,source_id TEXT NOT NULL,
 event_id TEXT NOT NULL UNIQUE,reason TEXT NOT NULL,
 PRIMARY KEY(source_kind,bot_id,scope_type,scope_id,source_id));
CREATE TABLE delivery_receipts(operation_id TEXT PRIMARY KEY,result_json TEXT NOT NULL);
CREATE TABLE delivery_associations(operation_id TEXT NOT NULL,message_id TEXT NOT NULL,PRIMARY KEY(operation_id,message_id));
CREATE TABLE send_batches(operation_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,fingerprint TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE send_batch_items(batch_id TEXT NOT NULL,position INTEGER NOT NULL,operation_id TEXT NOT NULL UNIQUE,payload TEXT NOT NULL,status TEXT NOT NULL,PRIMARY KEY(batch_id,position));
