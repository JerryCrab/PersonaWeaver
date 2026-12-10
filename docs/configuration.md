# 配置与生效边界

唯一现行配置是数据目录 `config.json`，版本 4；旧 TOML 不在线兼容，升级时由部署者在隔离环境重新确认配置。API/后台以内容摘要 If-Match 做 CAS。所有密钥字段只允许环境变量名，拒绝 URL 内凭据。

| 字段 | 默认 | 生效方式 |
|---|---|---|
| enabled | false | 后台启动/暂停接纳；发送端同步复核 |
| 人格（数据库） | 六项结构化模板 | 后台按 bot_id 编辑，epoch 冻结版本，新 epoch 采用 |
| model.base_url / id | DeepSeek HTTPS / deepseek-flash | 当前只接 Responses，需明确支持该路由；已有输入后冻结 |
| model.api_key_env | PW_MODEL_KEY | 从本体环境读取，不存值 |
| model.context_window / max_output_tokens / max_tokens | 1048576 / 393216 / 8192 | 模型窗口 / 最大输出能力 / 聊天每步输出；已有会话需明确切换 |
| rotation.target_tokens / execution | 262144 / 提取32768、总结16384 | 日常目标和阶段输出分离，暂停空闲保存 |
| media / transport | 单图16MiB、单消息24MiB、请求40MiB / WS及IPC64MiB | 原图bytes与JSON bytes独立；暂停空闲保存 |
| napcat.enabled / url / bot_id | false / ws://127.0.0.1:3001 / 空 | 后台配置后连接；QQ 身份必须匹配 |
| napcat.token_env | PW_NAPCAT_TOKEN | 本体环境变量 |
| bridge.enabled / port | false / 8766 | 后台连接开关；仅 loopback |
| bridge.token_env | PW_BRIDGE_TOKEN | 本体和宿主相同受控秘密 |
| permissions.master_accounts | [] | CLI 建户显式加入；每次请求复核 |
| web.host / port | 127.0.0.1 / 8765 | 后台保存后重启；显示当前实际值 |
| web.auth | 5次失败/300秒锁定、12小时绝对/30分钟空闲 | 后续认证请求 |

scope 启用、静默和 adapter 绑定在控制表中，由后台操作。默认无任何启用 scope，私聊必须单独配置。

OlivOS 薄桥从环境读取 `PW_BRIDGE_URL`（默认 ws://127.0.0.1:8766）、`PW_BRIDGE_TOKEN` 和 `PW_BRIDGE_STATE`（独立本地交付去重目录）。不读取/改写旧 OlivOS 产品运行数据。

## 已有会话的人工 model 切换

先全局暂停并等待空闲；在配置页编辑 model 后，使用“明确重置会话并切换模型”，确认影响。普通保存不能隐式修改已有会话的前缀。此入口仅允许修改 model，配置 CAS 防止覆盖旧页面。

切换重置所有已配置作用域的 session/epoch/generation，取消排队输入及未完成退场任务，旧绑定失效。记忆库和旧磁盘会话保留，但旧上下文不接续到新会话；这不是自动轮换或尾部 rebase。进程重新创建后加载新配置；模型连接是否成功以其后实际执行诊断为准，保存成功不代表远端 Provider 已验证。

`configuration_switches` 先持久记录目标并与会话重置同事务提交，再原子写配置。失败保持暂停并阻止普通配置修改/启动；点击“继续未完成配置切换”或重启完成同一操作，不重复递增 generation。操作处于 prepared 时不要手工编辑配置文件。全局暂停、四工人空闲及无 pending 发送/running 输入/退场构成切换屏障。

## 召回频率与距离

`recall.every_messages` 默认 1（1–1000），只计本 epoch 接纳到处理的群消息；人物首次发言和 outbox 更新不受该频率限制。`interval_seconds` 默认 0 关闭定时，可设 1–86400 秒；按最后一次词法召回时间计算，定时只追加到空闲边界，不唤醒模型。`distance_tokens=6000`、`distance_messages=80` 任一达到即在再次命中事件/知识时刷新，参照装载位置而非最近命中时间；画像不做距离刷新。`limit=8` 控制单次词法候选（1–50）。配置普通保存后下一次安全边界生效，不修改历史首部或重置 session。

已有 config.json 缺少 recall 时，启动会原子补入上述默认值，保留其余字段。schema12 启动时幂等检查管理表。schema9/10/11 必须离线迁移到新目录，禁止原地启动升级；按 [迁移说明](sqlite_schema.md) 核对冲突映射、取消状态及人工新会话。升级前备份整个独立数据目录。不要指向旧 OlivOS 数据目录。

## 人格与容量

人格由 bot_personas / persona_versions 唯一提供运行版本，epoch_personas 冻结 system。六项必填为姓名、身份、性格、说话风格、兴趣话题、安全守则；后四项为列表，兴趣与安全各有固定说明。可添加最多20项文本或列表字段。姓名最多80字符，其他文本最多30000字符，每列表最多50项、每项1000字符，总JSON最多60000字符。保存不更新活动epoch；自然轮换或明确上下文重置后生效。同bot多scope共用保存版本，各epoch独立冻结；不同bot隔离。

旧 config.persona 启动时先原文存入 persona_imports，再移除配置字段；后台确认后原文进入扩展字段，不能直接覆盖必填模板。初始化模板幂等，不覆盖数据库。

rotation 默认：target_tokens=262144、soft_percent=75、hard_percent=90、reserve_tokens=8192、summary_max_chars=12000、media_count=24、media_bytes=25165824、queue_capacity=1000。模型硬窗口1048576不等于日常轮换目标。接纳、pre-step、提取、总结、候选seed统一计算有效输入+最大阶段输出+提示预留；最终Provider请求另检查完整UTF-8 JSON bytes。tokenMeter仍是启发式估计与服务端usage基线，不能承诺精确计费；图片1024 token是本地保守估计，不是每图实测值。媒体超限不压缩、不丢图、不使用Files。详见[容量与超时](capacity_timeouts.md)。

模型/轮换预算是受管Node启动配置；调整rotation后需全局暂停、等待空闲并重启本体，使每步骤与协调器一致。后台保存rotation已要求同样空闲并重启受管Node。召回频率由Python安全边界读取。

正式参数全集由 `personaweaver/settings.py::fields()` 从唯一 DEFAULT schema 枚举；每项包含中文含义、默认、范围及生效方式，Web 分组表单和后端共用数值范围。模型 protocol 固定 openai-responses，不支持未验证的 Chat Completions 路由。模型检查是管理员显式合成请求，不创建业务 session。保存平台配置后总览核对 online/bots，不能用保存代替鉴权或模型验证。Web 非 auth 参数下次启动采用。

集中模板的初始值仅在 `personaweaver/prompt_defaults.json`，运行版本唯一存于 SQLite prompt_versions；绑定在 prompt_bindings。模板纯文字、不支持插值，拒绝 `{{...}}`/`${...}`，非空且最多30000字符。固定工具 schema 及程序权限不是可编辑模板。人格字段按 bot 单独编辑；context_protocol/环境角色/提取角色/兴趣/安全说明在新 epoch 冻结，其余按任务/操作首次使用冻结，保存不重置或取消任务。

单 bot 管理：总览统一编辑当前bot ID、全部作用域和权限名单，暂停空闲后联合CAS提交；配置字段仍沿用 `napcat.bot_id`，其值同时作为OlivOS本体当前身份约束。更换bot不是迁移或重命名记忆，旧域只读，新身份需禁用/静默且两平台连接关闭。其它页面用已配置目录联动选择。管理员名单是已有登录账号的授权范围，新密码/账号通过CLI admin初始化；总览不允许移除当前登录管理员。详见 [参数说明](parameters_prompts.md) 和 [运行指南](operations.md)。

## 模型凭据名称统一

新建配置默认只使用 `PW_MODEL_KEY`，没有旧名称自动回退。已有 config.json 中显式保存的名称不会被改写；用户采用时先暂停、等待任务/发送结算，在后台模型参数把 api_key_env 改为 PW_MODEL_KEY，按已有会话的显式配置切换/CAS流程提交，再在本体启动环境设置同名变量并重启。已有冻结任务仍遵循原版本；不要手改 prepared 配置切换。程序不自动加载 `.env.example`，该文件只列变量名，实际秘密应通过进程环境提供。专用回归可显式使用独立合成变量名，不构成产品默认或回退。

`system_rules` 仅保留旧模板原文，当前首部不使用它；协议使用 `context_protocol`。数据库 schema 12 不代表 epoch 格式兼容，跨格式升级见 [运行指南](operations.md#上下文格式升级)。

## v4.0.2 图片配置

media.describe_threshold为1–600整数，默认3；单条图片数严格大于阈值才内部逐图描述并退场。media.cache_bytes范围1MiB–4GiB，默认256MiB，限制登记的图片缓存，不包括历史请求证据或备份。修改需要暂停并等待空闲，受管dsh重建。硬预算始终优先，阈值不能使超大单条输入绕过限制。

### 静态牌堆与许可

牌堆不是运行时可写参数：停机编辑`<data-dir>/decks.json`、重启校验加载，用户文件整体替代包内默认且升级不覆盖。完整JSON示例、schema v1及错误见[静态牌堆配置](card_decks.md)。升级前备份该文件；管理台资产包不包含它。项目许可证为GPL-3.0-only，安装包附顶层LICENSE；依赖许可分别保留。
