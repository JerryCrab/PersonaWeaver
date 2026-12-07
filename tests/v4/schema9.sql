CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE conversations (
 id TEXT PRIMARY KEY, bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 group_name TEXT, group_owner_id TEXT,
 group_admin_ids_json TEXT NOT NULL DEFAULT '[]',
 group_roles_captured_at TEXT,
 group_roles_status TEXT NOT NULL DEFAULT 'unknown',
 UNIQUE(bot_id,scope_type,scope_id)
);
CREATE TABLE conversation_messages (
 id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('user','assistant','system')),
 user_id TEXT, display_name TEXT, content_json TEXT NOT NULL,
 created_at TEXT NOT NULL, request_id TEXT,
 FOREIGN KEY(conversation_id) REFERENCES conversations(id)
);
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
CREATE TABLE bots (
 bot_id TEXT PRIMARY KEY, platform TEXT NOT NULL,
 trigger_words_json TEXT NOT NULL, persona_file TEXT NOT NULL,
 persona_sha256 TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE user_memories (
 id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL,
 conversation_id TEXT NOT NULL, user_id TEXT NOT NULL, fact TEXT NOT NULL,
 consent_status TEXT NOT NULL, source TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(bot_id,conversation_id,user_id,fact)
);
CREATE TABLE group_settings (
 bot_id TEXT NOT NULL, group_id TEXT NOT NULL,
 passive_enabled INTEGER NOT NULL DEFAULT 1,
 active_enabled INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
 PRIMARY KEY(bot_id,group_id)
);
CREATE TABLE runtime_emotions (
 bot_id TEXT NOT NULL, conversation_id TEXT NOT NULL, mood TEXT NOT NULL,
 activity INTEGER NOT NULL, fondness_json TEXT NOT NULL DEFAULT '{}',
 updated_at TEXT NOT NULL, PRIMARY KEY(bot_id,conversation_id)
);
CREATE TABLE api_calls (
 id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL,
 conversation_type TEXT NOT NULL, conversation_id TEXT, user_id TEXT,
 request_type TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER,
 output_tokens INTEGER, duration_ms INTEGER, status TEXT NOT NULL,
 request_id TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 1,
 error_code TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL
);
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
 source_event_keys_json TEXT NOT NULL DEFAULT '[]', first_seen_at TEXT,
 memory_updated_at TEXT NOT NULL, extractor_model TEXT NOT NULL DEFAULT '',
 extraction_status TEXT NOT NULL CHECK(extraction_status IN ('complete','partial','failed')),
 PRIMARY KEY(bot_id,scope_type,scope_id,person_id)
);
CREATE TABLE memory_extraction_runs (
 run_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')), scope_id TEXT NOT NULL,
 trigger_type TEXT NOT NULL CHECK(trigger_type IN ('daily','post_reply_probability','manual')),
 period_start TEXT NOT NULL, period_end TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','running','complete','partial','failed','cancelled')),
 request_id TEXT NOT NULL, message_count INTEGER NOT NULL DEFAULT 0,
 source_message_total INTEGER, source_message_loaded INTEGER,
 source_char_total INTEGER, source_truncated_messages INTEGER,
 batch_total INTEGER, batch_complete INTEGER, batch_failed INTEGER,
 person_total INTEGER, person_complete INTEGER, person_no_stable_facts INTEGER,
 person_partial INTEGER, person_failed INTEGER, person_skipped INTEGER,
 event_candidate_count INTEGER, event_final_count INTEGER,
 result_summary_json TEXT, manual_request_id TEXT,
 error_code TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
 started_at TEXT, finished_at TEXT,
 UNIQUE(bot_id,scope_type,scope_id,trigger_type,period_start,period_end)
);
CREATE TABLE memory_extraction_batches (
 batch_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
 batch_kind TEXT NOT NULL, batch_index INTEGER NOT NULL,
 target_person_id TEXT NOT NULL DEFAULT '',
 period_start TEXT NOT NULL, period_end TEXT NOT NULL,
 first_message_key TEXT NOT NULL DEFAULT '', last_message_key TEXT NOT NULL DEFAULT '',
 message_count INTEGER NOT NULL DEFAULT 0, input_chars INTEGER NOT NULL DEFAULT 0,
 truncated_message_count INTEGER NOT NULL DEFAULT 0,
 request_id TEXT NOT NULL, status TEXT NOT NULL
  CHECK(status IN ('queued','running','complete','failed','cancelled')),
 attempts INTEGER NOT NULL DEFAULT 0, error_code TEXT NOT NULL DEFAULT '',
 result_json TEXT,
 created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
 FOREIGN KEY(run_id) REFERENCES memory_extraction_runs(run_id) ON DELETE CASCADE,
 UNIQUE(run_id,batch_kind,target_person_id,batch_index)
);
CREATE TABLE memory_manual_requests (
 request_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL,
 requested_by_id TEXT NOT NULL DEFAULT '', requested_by_name TEXT NOT NULL DEFAULT '',
 reply_scope_type TEXT NOT NULL CHECK(reply_scope_type IN ('group','private')),
 reply_scope_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','running','complete','partial','failed','cancelled')),
 run_total INTEGER NOT NULL DEFAULT 0, run_complete INTEGER NOT NULL DEFAULT 0,
 run_partial INTEGER NOT NULL DEFAULT 0, run_failed INTEGER NOT NULL DEFAULT 0,
 run_skipped INTEGER NOT NULL DEFAULT 0, summary_json TEXT NOT NULL DEFAULT '{}',
 notification_status TEXT NOT NULL DEFAULT 'query_only'
  CHECK(notification_status IN ('query_only','pending','sent','failed')),
 created_at TEXT NOT NULL, finished_at TEXT
);
CREATE TABLE event_versions (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL, scope_id TEXT NOT NULL,
 event_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 kind TEXT NOT NULL CHECK(kind IN ('short','long')), snapshot_json TEXT NOT NULL,
 created_at TEXT NOT NULL, PRIMARY KEY(bot_id,scope_type,scope_id,event_id,revision)
);
CREATE TABLE event_legacy_keys (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL, scope_id TEXT NOT NULL,
 kind TEXT NOT NULL, event_key TEXT NOT NULL, event_id TEXT NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,kind,event_key)
);
CREATE TABLE event_merge_links (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL, scope_id TEXT NOT NULL,
 input_id TEXT NOT NULL, input_revision INTEGER NOT NULL,
 output_id TEXT NOT NULL, output_revision INTEGER NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,input_id,input_revision,output_id,output_revision),
 FOREIGN KEY(bot_id,scope_type,scope_id,input_id,input_revision)
 REFERENCES event_versions(bot_id,scope_type,scope_id,event_id,revision),
 FOREIGN KEY(bot_id,scope_type,scope_id,output_id,output_revision)
 REFERENCES event_versions(bot_id,scope_type,scope_id,event_id,revision)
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
 source_message_ids_json TEXT NOT NULL,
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
 source_event_refs_json TEXT NOT NULL,
 source_message_ids_json TEXT NOT NULL,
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
 source_refs_json TEXT NOT NULL,
 reason TEXT NOT NULL,
 input_fingerprint TEXT NOT NULL,
 result TEXT NOT NULL,
 created_at TEXT NOT NULL,
 UNIQUE(bot_id,scope_type,scope_id,idempotency_key));
CREATE TABLE working_sessions (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 session_id TEXT PRIMARY KEY NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1,
 state TEXT NOT NULL CHECK(state IN ('active','waiting','closed')),
 topic TEXT NOT NULL DEFAULT '',
 summary TEXT NOT NULL DEFAULT '',
 summary_source_refs_json TEXT NOT NULL DEFAULT '[]',
 open_items_json TEXT NOT NULL DEFAULT '[]',
 recent_message_refs_json TEXT NOT NULL DEFAULT '[]',
 memory_refs_json TEXT NOT NULL DEFAULT '[]',
 created_at TEXT NOT NULL,
 last_relevant_human_at TEXT NOT NULL,
 hard_deadline TEXT NOT NULL,
 closed_at TEXT,
 close_reason TEXT NOT NULL DEFAULT '',
 reply_count INTEGER NOT NULL DEFAULT 0,
 llm_call_count INTEGER NOT NULL DEFAULT 0, last_activity_at TEXT NOT NULL DEFAULT '', last_reply_activity_at TEXT NOT NULL DEFAULT '',
 UNIQUE(bot_id,scope_type,scope_id,session_id));
CREATE TABLE session_sources (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 session_id TEXT NOT NULL,
 source_kind TEXT NOT NULL CHECK(source_kind IN ('observed','confirmed_delivery')),
 source_id TEXT NOT NULL,
 accepted_revision INTEGER NOT NULL,
 trusted_at TEXT NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,session_id,source_kind,source_id),
 FOREIGN KEY(bot_id,scope_type,scope_id,session_id) REFERENCES working_sessions(bot_id,scope_type,scope_id,session_id) ON DELETE CASCADE);
CREATE TABLE outgoing_deliveries (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 output_id TEXT NOT NULL,
 session_id TEXT NOT NULL,
 expected_revision INTEGER NOT NULL,
 segment_index INTEGER NOT NULL,
 text TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','confirmed','failed','unknown')),
 platform_message_id TEXT,
 sent_at TEXT,
 error_code TEXT NOT NULL DEFAULT '', completed_at TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(output_id,segment_index),
 FOREIGN KEY(bot_id,scope_type,scope_id,session_id) REFERENCES working_sessions(bot_id,scope_type,scope_id,session_id) ON DELETE CASCADE);
CREATE TABLE session_archives (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 session_id TEXT NOT NULL,
 terminal_revision INTEGER NOT NULL,
 fragment INTEGER NOT NULL,
 local_date TEXT NOT NULL,
 event_id TEXT NOT NULL,
 event_revision INTEGER NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,session_id,terminal_revision,fragment),
 FOREIGN KEY(bot_id,scope_type,scope_id,event_id,event_revision) REFERENCES event_versions(bot_id,scope_type,scope_id,event_id,revision));
CREATE TABLE participation_state (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 in_flight TEXT,
 in_flight_deadline TEXT,
 next_check_at TEXT,
 last_checked_cursor INTEGER NOT NULL DEFAULT 0,
 stopped_until TEXT,
 PRIMARY KEY(bot_id,scope_type,scope_id));
CREATE TABLE memory_dependencies (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 source_kind TEXT NOT NULL,
 source_id TEXT NOT NULL,
 source_revision INTEGER NOT NULL,
 target_kind TEXT NOT NULL,
 target_id TEXT NOT NULL,
 target_revision INTEGER NOT NULL,
 PRIMARY KEY(bot_id,scope_type,scope_id,source_kind,source_id,source_revision,target_kind,target_id,target_revision));
CREATE TABLE memory_invalidations (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 kind TEXT NOT NULL,
 record_id TEXT NOT NULL,
 revision INTEGER NOT NULL,
 generation INTEGER NOT NULL,
 reason TEXT NOT NULL,
 needs_review INTEGER NOT NULL CHECK(needs_review IN (0,1)),
 PRIMARY KEY(bot_id,scope_type,scope_id,kind,record_id));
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
CREATE TABLE llm_calls (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 call_id TEXT PRIMARY KEY NOT NULL,
 request_id TEXT NOT NULL,
 task_type TEXT NOT NULL,
 prompt_hash TEXT NOT NULL,
 config_revision TEXT NOT NULL,
 source_fingerprint TEXT NOT NULL,
 parent_call_ids_json TEXT NOT NULL DEFAULT '[]',
 chain_id TEXT NOT NULL DEFAULT '',
 run_id TEXT,
 batch_id TEXT,
 session_id TEXT,
 model TEXT NOT NULL,
 thinking_requested INTEGER NOT NULL,
 thinking_applied INTEGER,
 history_json TEXT NOT NULL DEFAULT '{}',
 input_estimate INTEGER,
 input_tokens INTEGER,
 output_tokens INTEGER,
 duration_ms INTEGER,
 status TEXT NOT NULL,
 validation_status TEXT,
 commit_status TEXT,
 request_json TEXT,
 output_text TEXT,
 error_code TEXT,
 created_at TEXT NOT NULL,
 UNIQUE(bot_id,scope_type,scope_id,call_id));
CREATE TABLE llm_attempts (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 attempt_id TEXT PRIMARY KEY NOT NULL,
 call_id TEXT NOT NULL,
 attempt_index INTEGER NOT NULL,
 status TEXT NOT NULL,
 duration_ms INTEGER,
 error_code TEXT,
 created_at TEXT NOT NULL,
 FOREIGN KEY(bot_id,scope_type,scope_id,call_id) REFERENCES llm_calls(bot_id,scope_type,scope_id,call_id) ON DELETE CASCADE,
 UNIQUE(call_id,attempt_index));
CREATE TABLE maintenance_jobs (
 bot_id TEXT NOT NULL,
 scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL,
 job_id TEXT PRIMARY KEY NOT NULL,
 task_type TEXT NOT NULL,
 idempotency_key TEXT NOT NULL,
 generation INTEGER NOT NULL,
 payload_json TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','running','complete','failed','cancelled','expired')),
 attempts INTEGER NOT NULL DEFAULT 0,
 next_attempt_at TEXT,
 created_at TEXT NOT NULL,
 error_code TEXT NOT NULL DEFAULT '',
 UNIQUE(bot_id,scope_type,scope_id,idempotency_key));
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
CREATE TABLE event_memories_short_term (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL, period_start TEXT NOT NULL, period_end TEXT NOT NULL,
 participants_json TEXT NOT NULL, keywords_json TEXT NOT NULL, summary TEXT NOT NULL,
 entries_json TEXT NOT NULL, source_message_count INTEGER NOT NULL DEFAULT 0,
 extractor_model TEXT NOT NULL DEFAULT '',
 extraction_status TEXT NOT NULL CHECK(extraction_status IN ('complete','partial','failed')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 event_id TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0), source_refs_json TEXT NOT NULL DEFAULT '[]', UNIQUE(bot_id,scope_type,scope_id,event_id)
);
CREATE TABLE event_memories_long_term (
 bot_id TEXT NOT NULL, scope_type TEXT NOT NULL CHECK(scope_type IN ('group','private')),
 scope_id TEXT NOT NULL, period_start TEXT NOT NULL, period_end TEXT NOT NULL,
 participants_json TEXT NOT NULL, keywords_json TEXT NOT NULL, summary TEXT NOT NULL,
 entries_json TEXT NOT NULL, source_message_count INTEGER NOT NULL DEFAULT 0,
 extractor_model TEXT NOT NULL DEFAULT '',
 extraction_status TEXT NOT NULL CHECK(extraction_status IN ('complete','partial','failed')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 event_id TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0), source_refs_json TEXT NOT NULL DEFAULT '[]', UNIQUE(bot_id,scope_type,scope_id,event_id)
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
CREATE INDEX idx_memory_runs_scope_time ON memory_extraction_runs(bot_id,scope_type,scope_id,period_start,status);
CREATE INDEX idx_memory_runs_manual_request ON memory_extraction_runs(manual_request_id);
CREATE INDEX idx_memory_batches_run_status ON memory_extraction_batches(run_id,status,batch_kind);
CREATE UNIQUE INDEX idx_memory_batches_request ON memory_extraction_batches(request_id);
CREATE UNIQUE INDEX idx_session_focus ON working_sessions(bot_id,scope_type,scope_id) WHERE state IN ('active','waiting');
CREATE INDEX idx_dependencies_source ON memory_dependencies(bot_id,scope_type,scope_id,source_kind,source_id);
CREATE INDEX idx_calls_scope_time ON llm_calls(bot_id,scope_type,scope_id,created_at,call_id);
CREATE INDEX idx_sessions_scope_time ON working_sessions(bot_id,scope_type,scope_id,created_at,session_id);
CREATE INDEX idx_short_term_scope_time ON event_memories_short_term(bot_id,scope_type,scope_id,period_start,event_id);
CREATE INDEX idx_long_term_scope_time ON event_memories_long_term(bot_id,scope_type,scope_id,period_start,event_id);
CREATE TRIGGER profile_capacity_insert
          BEFORE INSERT ON profile_entries
          WHEN NEW.in_current=1 AND NEW.status IN ('active','disputed')
          BEGIN
            SELECT CASE WHEN (
              SELECT count(*) FROM profile_entries
              WHERE bot_id=NEW.bot_id AND scope_type=NEW.scope_type AND scope_id=NEW.scope_id
              AND person_id=NEW.person_id AND entry_id<>NEW.entry_id
              AND in_current=1 AND status IN ('active','disputed')
            )>=10 THEN RAISE(ABORT,'profile capacity exceeded') END;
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
            )>=10 THEN RAISE(ABORT,'profile capacity exceeded') END;
          END;
CREATE UNIQUE INDEX idx_profile_preferred_address
      ON profile_entries(bot_id,scope_type,scope_id,person_id)
      WHERE category='preferred_address' AND status='active' AND in_current=1;
