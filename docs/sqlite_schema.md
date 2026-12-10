# SQLite schema

数据库为数据目录中的 `memory.sqlite`。当前 schema 12，基础表定义见 [schema.sql](../personaweaver/schema.sql)，附加管理表见 [administration.sql](../personaweaver/administration.sql)。后者在 schema 12 内幂等建立；schema 号、配置版本 4、epoch 格式 5、记忆投影版本 2 不能互相代替。字段、CHECK、外键、默认值与索引以这两份 DDL 为准。

## 表与职责

| 分组 | 表 | 保存内容 |
|---|---|---|
| 版本与迁移 | `schema_meta`, `migration_archives`, `event_migration_map` | schema/特性标记；旧控制数据归档；冲突事件身份到新 ID 的确定性映射。 |
| 原始观察与附件 | `observed_messages`, `media_assets` | 平台消息、身份、segments、reply/mention 与本地附件定位；运行记录不属于逐事实来源图。 |
| 事件记忆 | `event_memories`, `event_versions` | 当前事件与按 revision 保存的历史 snapshot；当前状态删除仍保留版本历史。 |
| 人物记忆 | `person_memories_long_term`, `person_profiles`, `profile_entries` | 旧段落画像与当前结构化画像、条目；旧段落以 legacy_description 明示，不伪造结构化条目。 |
| 知识记忆 | `knowledge_memories`, `knowledge_entries` | 作用域知识集合及条目，保留类别、依据、状态和 revision。 |
| 记忆写入与索引 | `memory_operations`, `memory_index_jobs`, `memory_index_terms`, `deletion_markers`, `memory_changes` | 幂等 operation/指纹、索引任务/词项、删除代次与 MemoryChanged outbox。 |
| 认证与审计 | `admin_accounts`, `admin_sessions`, `admin_actions` | 密码摘要、登录会话与管理操作审计；账号资格仍须匹配配置的主控名单。 |
| 作用域与输入 | `scopes`, `archived_scopes`, `inputs`, `obligations` | 当前 bot/scope/adapter、epoch/session/generation、历史目录标记、持久输入和 require 回复义务。 |
| 交付 | `deliveries`, `delivery_receipts`, `delivery_associations`, `send_batches`, `send_batch_items` | 逐项发送状态、实际回执、输入履约关联，以及有序批次与指纹。 |
| 控制与恢复 | `jobs`, `control_operations`, `retirement_operations`, `configuration_switches`, `runtime_diagnostics` | 后台作业、控制/退场操作、配置文件切换意图及无正文诊断。 |
| 召回与装载 | `recall_epochs`, `recall_people`, `recall_batches`, `recall_loads`, `recall_failures`, `request_metrics` | epoch游标、已发言人物、待确认计划、装载实例与位置、失败重试及请求测量元数据。 |
| 提取分支 | `extraction_tasks`, `extraction_stages`, `extraction_reads`, `extraction_commits`, `epoch_blocks`, `input_turn_boundaries` | 父子/快照绑定、阶段结果、读取CAS版本、真实提交回执、合同阻断与完整turn边界。 |
| 人格 | `bot_personas`, `persona_versions`, `epoch_personas`, `persona_imports` | bot当前人格、不可变版本、epoch冻结完整首部及待确认旧配置原文。 |
| 轮换与预算 | `rotations`, `conversation_summaries`, `scope_pressure`, `input_continuations` | 轮换checkpoint、总结、容量压力和已接纳输入的续接意图。 |
| 模板 | `prompt_versions`, `prompt_bindings` | 集中模板版本与epoch/任务/操作的首次使用冻结快照。 |
| 上下文与观察 | `context_contracts`, `model_requests`, `observation_events`, `observation_surfaces` | 首部格式准入；真实请求attempt索引、输出/usage；原生事件关联及最近观测surface。 |
| 资产导入 | `asset_imports` | 导入 operation、指纹和状态，保障恢复幂等。 |

## 关系与事务

业务记忆按 bot_id/scope_type/scope_id 隔离，事件使用 event_id，人物使用 person_id，知识条目使用 entry_id。写入时比较 revision、读取快照及删除代次，operation ID 重用必须具有相同指纹。记忆正文、版本、幂等结果、提取提交回执和 outbox 同事务提交；网络调用在短事务外执行。

scope 保存当前 session/epoch/generation，提取和发送绑定相应代次；重置后旧代次不能继续写入或外发。人物/知识撤销条目保留 revoked，事件以 memory_status=deleted 表示撤销。没有逐事实来源边，也不按来源级联删除派生记忆。

`recall_loads` 的部分唯一索引约束每 session/key 一个 active 实例。计划先入 SQLite，dsh 执行并 flush 后确认；已确认计划删除正文副本，仅保留审计定位。`input_turn_boundaries` 约束 fork 截止点为已完成 turn。`extraction_reads` 和删除代次用于写入 CAS，不能作为事实来源查询。

配置切换先在事务中写 `configuration_switches` prepared 意图和关联状态，再原子写 config.json；失败继续同一操作，不局部回滚或重复重置 generation。任务领取/attempt 与模板绑定同事务；模板版本不可覆盖。移除 scope 使用 `archived_scopes` 保留历史身份，重新加入创建新 epoch。

`context_contracts` 只登记当前格式首部准入；旧标记/无标记不会补成当前合同。`model_requests` 含实际 attempt、body_hash/body_bytes、status、metadata_json、output_json 和 stats_json；完整请求正文在 `requests/<前两位>/<sha256>.json.gz`，SQLite 不重复存完整 body。模型输出仍可能含私密内容。原生聊天和工具日志在 `dsh/`，观察索引不取代原生日志或驱动执行。

## 迁移与兼容

在线 Database 拒绝旧 schema。`migrate.py` 仅从 schema 9/10/11 的只读一致副本创建新 schema 12，并校验外键与完整性；源库和 `.v9-backup`/`.v10-backup`/`.v11-backup` 保留。命令见 [运行指南](operations.md#数据库迁移)。

schema 9/10 的短/长事件统一为 event_memories。唯一 ID 原样保留；短/长同 ID 或跨域全局 ID 冲突时，全部冲突身份都获确定性 `migrated-event-<UUID5>`，不任选一方覆盖。event_migration_map 记录旧身份、新 ID 和原因；版本、outbox、删除标记和操作目标同步映射。旧来源字段递归清除，正文业务内容保留，不补造源库没有的历史行。旧工作会话和来源依赖图不进入现行库。

schema 11 的事件 ID/revision/版本 JSON 保留；增加人格、轮换等管理结构。旧控制/读取/提交/装载记录按迁移策略归档，scope 禁用，旧 epoch 阻断；未完成输入/任务停止，pending 交付改 unknown，未发批次项取消，pending 义务禁止补答。已提交记忆不回滚，旧登录会话不迁移。迁移后的会话须管理员明确重置，不能直接接续旧工具合同。

可用 `PYTHONPATH=.. .venv/bin/python scripts/verify_migration.py /path/to/source.sqlite` 在独立临时目标验证保留列、历史、转换和源 hash；审计源应没有非空 WAL，必要时先制作一致备份。单库迁移不搬运配置、附件或 dsh 日志。

schema 12 内首次建立 Prompt 表时，`schema_meta.p5_prompt_migration` 记录默认快照迁移来源；已有 Prompt 表不在重启时按 attempt 补造缺失绑定。不要删表或改标记触发重新迁移。新上下文格式需要另行 [停机升级](operations.md#上下文格式升级)，同 schema 并不保证旧 epoch 可续用。恢复必须使用匹配程序及完整目录备份，不能只覆盖数据库。

## v4.0.2 feature 1

基础schema_version仍12，增量标记v402_feature_version=1。memory_write_attempts记录job/phase/operation/method/target、白名单error与resolved；card_draws保存宿主operation的参数指纹及原抽牌结果；media_cleanup保存退役session的pending/complete回收结果。profile_capacity_insert/update事务内更新为100，其他字段/历史不改写。dsh/media-v402/journal.json是版本1的图片状态与引用账本；先原子flush意图，再维护surface或unlink，重试按同一ID恢复。

R402-1：memory_write_attempts.target对create失败存储独立mwf_失败标记，对成功存储commit标记；不再以create共同分组。失败登记、成功提交和显式所列失败解除均在同一写锁/事务内，savepoint回滚业务写入后仍持久登记失败。没有新增SQL表或改变schema12。


## v4.0.3 人格演化

schema12 加法新增 persona_structures、persona_evolutions、persona_import_archives 及 v403_feature_version=1。旧历史原文不改，稳定ID持久映射；所有新写路径共享revision CAS，版本不自动裁剪。见 [人格存储](persona_evolution.md#存储迁移导出和升级)。
