# 参数与 Prompt 参考

配置参数来自 `personaweaver/config.py::DEFAULT`，范围与生效方式对应 `settings.py::fields()`。下表数值区间包含两端；端口 0 表示随机分配。全局配置以内容摘要 If-Match 做 CAS，人格/模板有独立整数 revision，总览采用联合 revision；冲突拒绝整批提交。

| 参数 | 含义 | 默认 | 合法范围 | 生效方式 |
|---|---|---|---|---|
| `version` | 配置合同版本（固定） | `4` | 固定 | 立即生效 |
| `enabled` | 全局接纳开关 | `false` | true / false | 立即生效 |
| `rotation.target_tokens` | 日常会话目标 / token | `262144` | 2048–1048576 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.soft_percent` | 日常目标提取软水位 / % | `75` | 10–94 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.hard_percent` | 日常目标停止硬水位 / % | `90` | 11–95 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.reserve_tokens` | 提取提示预留 / token | `8192` | 256–100000 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.summary_max_chars` | 总结上限 / 字符 | `12000` | 100–30000 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.media_count` | 上下文图片上限 / 张 | `24` | 1–600 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.media_bytes` | 累计上下文原图 / bytes | `25165824` | 1024–67108864 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `rotation.queue_capacity` | 队列容量 / 项 | `1000` | 1–10000 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `recall.every_messages` | 每 N 条消息召回 | `1` | 1–1000 | 下一安全边界 |
| `recall.interval_seconds` | 定时召回间隔 / 秒（0 关闭） | `0` | 0–86400 | 下一安全边界 |
| `recall.distance_tokens` | 刷新距离 / token | `6000` | 1–1000000 | 下一安全边界 |
| `recall.distance_messages` | 刷新距离 / 消息 | `80` | 1–100000 | 下一安全边界 |
| `recall.limit` | 单次召回上限 / 条 | `8` | 1–50 | 下一安全边界 |
| `model.protocol` | 协议（当前仅 Responses） | `"openai-responses"` | 固定 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `model.base_url` | 模型 API 根地址（追加 /responses） | `"https://api.deepseek.com/v1"` | 非空/格式及关系校验 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `model.id` | 真实模型 ID | `"deepseek-flash"` | 非空/格式及关系校验 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `model.api_key_env` | API 凭据环境变量名 | `"PW_MODEL_KEY"` | 非空/格式及关系校验 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `model.context_window` | 模型硬窗口 / token | `1048576` | 512–1048576 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `model.max_output_tokens` | 模型最大输出能力 / token | `393216` | 512–393216 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `model.max_tokens` | 普通聊天输出（含 reasoning）/ token | `8192` | 512–65536 | 无会话时保存；已有会话需暂停并明确重置切换 |
| `execution.extract_output_tokens` | 提取输出（含 reasoning）/ token | `32768` | 512–65536 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.summary_output_tokens` | 总结输出（含 reasoning）/ token | `16384` | 512–32768 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.stream_idle_seconds` | 模型流空闲期限 / 秒 | `300` | 1–1800 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.chat_deadline_seconds` | 普通执行总期限 / 秒 | `600` | 1–7200 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.extract_deadline_seconds` | 提取阶段总期限 / 秒 | `1800` | 1–7200 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.summary_deadline_seconds` | 总结总期限 / 秒 | `1800` | 1–7200 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.rpc_timeout_seconds` | 管理短 RPC 等待 / 秒 | `30` | 1–120 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `execution.cancel_grace_seconds` | 取消确认宽限 / 秒 | `10` | 1–60 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `media.single_image_bytes` | 单张原图 / bytes | `16777216` | 1024–33554432 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `media.message_image_bytes` | 单消息原图合计 / bytes | `25165824` | 1024–33554432 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `media.request_body_bytes` | 完整模型请求 JSON / UTF-8 bytes | `41943040` | 1048576–50331648 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `media.download_timeout_seconds` | 原图下载超时 / 秒 | `30` | 1–300 | 暂停且空闲后保存；受管 dsh 重新创建 |
| `transport.ws_max_bytes` | 平台 WS 入站 / bytes | `67108864` | 4194304–134217728 | 暂停且空闲后保存；重建 dsh 与平台连接 |
| `transport.ipc_max_bytes` | 本体到 dsh JSONL 单行 / bytes | `67108864` | 4194304–134217728 | 暂停且空闲后保存；重建 dsh 与平台连接 |
| `napcat.enabled` | NapCat 连接开关 | `false` | true / false | 保存后重建连接；在线状态另行核查 |
| `napcat.url` | OneBot 正向 WS 地址 | `"ws://127.0.0.1:3001"` | 非空/格式及关系校验 | 保存后重建连接；在线状态另行核查 |
| `napcat.token_env` | 鉴权凭据环境变量名 | `"PW_NAPCAT_TOKEN"` | 非空/格式及关系校验 | 保存后重建连接；在线状态另行核查 |
| `napcat.bot_id` | 机器人 QQ 身份 | `""` | 非空/格式及关系校验 | 总览暂停空闲后统一保存；换身份确认，旧域只读、平台关闭 |
| `bridge.enabled` | OlivOS 桥监听开关 | `false` | true / false | 保存后重建连接；在线状态另行核查 |
| `bridge.port` | 监听端口（0 随机） | `8766` | 0–65535 | 保存后重建连接；在线状态另行核查 |
| `bridge.token_env` | 鉴权凭据环境变量名 | `"PW_BRIDGE_TOKEN"` | 非空/格式及关系校验 | 保存后重建连接；在线状态另行核查 |
| `permissions.master_accounts` | 主控账号标识 / 每行一项 | `[]` | 账号标识列表 | 总览统一保存；保留当前管理员，后续认证请求生效 |
| `web.host` | 回环监听地址（固定） | `"127.0.0.1"` | 固定 | 重启本体后生效 |
| `web.port` | 监听端口（0 随机） | `8765` | 0–65535 | 重启本体后生效 |
| `web.worker_count` | HTTP 工人数 | `4` | 1–16 | 重启本体后生效 |
| `web.queue_capacity` | 队列容量 / 项 | `32` | 1–256 | 重启本体后生效 |
| `web.request_timeout_seconds` | 请求超时 / 秒 | `10` | 1–60 | 重启本体后生效 |
| `web.max_body_bytes` | 请求体上限 / 字节 | `1048576` | 1024–4194304 | 重启本体后生效 |
| `web.auth.max_failures` | 登录失败次数 | `5` | 1–1000 | 后续认证请求生效 |
| `web.auth.lockout_seconds` | 锁定 / 秒 | `300` | 1–604800 | 后续认证请求生效 |
| `web.auth.absolute_timeout_seconds` | 登录绝对有效期 / 秒 | `43200` | 1–604800 | 后续认证请求生效 |
| `web.auth.idle_timeout_seconds` | 登录空闲有效期 / 秒 | `1800` | 1–604800 | 后续认证请求生效 |

字符串的具体 URL/身份/环境变量名约束由 config 校验；bot ID 可在初始化时为空。整数不接受 bool。`soft_percent < hard_percent`，各阶段输出不得超过模型最大输出能力，硬水位扣除最大阶段输出与提示预留后至少剩 512 token。URL 拒绝 userinfo/query/fragment，凭据字段只存环境变量名。预算、图片/传输关系和旧配置缺项继承见 [容量与超时](capacity_timeouts.md)。

scope 字段在数据库控制目录而非 config.json：bot_id、scope_type（group/private）、scope_id、adapter（napcat/olivos）、enabled、silent。在总览批量配置，同一域仅一个 adapter；新增域默认关闭静默。移除保留历史并取消排队工作，重新加入生成新 epoch。更换 bot 不复制或改名记忆。人格六项必填与扩展字段见 [配置说明](configuration.md)。

## 模板

初始模板仅来自 `personaweaver/prompt_defaults.json`，运行版本在 `prompt_versions`，首次使用快照在 `prompt_bindings`。模板是非空纯文字，最多 30000 字符，不支持插值，拒绝 `{{...}}`/`${...}`。工具 schema 与阶段 guard 不可由模板解除。保存不改写已冻结 head/job，不重置 epoch 或取消任务。

| 模板键 | 用途 | 生效范围 |
|---|---|---|
| `system_rules` | 旧版system规则（当前合同不使用，保留原文） | 仅保留旧原文，当前首部不使用 |
| `persona_interest` | 人格兴趣引导 | 新 epoch；提取分支沿用父 epoch 冻结值 |
| `persona_safety` | 人格安全引导 | 新 epoch；提取分支沿用父 epoch 冻结值 |
| `extract_common` | 提取公共说明 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `extract_event` | 事件提取 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `extract_profile` | 人物提取 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `extract_knowledge` | 知识提取 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `summary` | 轮换总结 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `task_notice` | 提取任务数据边界 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `continuation` | 预算暂停后的接续 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `reminder` | 必须回复的补提醒 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `memory_change` | 记忆变更通知 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `knowledge_read` | 部分知识读取说明 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `rotation_request` | 自动轮换更新意图 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `connection_check` | 显式合成连通检查 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `job_result` | 任务结果通知 | 新任务/新操作首次使用；重试沿用冻结版本 |
| `context_protocol` | 当前合同元任务与消息协议 | 新 epoch；提取分支沿用父 epoch 冻结值 |
| `context_environment_notice` | 冻结环境角色说明 | 新 epoch；提取分支沿用父 epoch 冻结值 |
| `context_extract_notice` | 冻结提取分支角色说明 | 新 epoch；提取分支沿用父 epoch 冻结值 |

任务领取/attempt 与首次模板冻结同事务提交，补提醒计数与模板绑定也同事务提交。后台展示保存版本和最近绑定版本；不能把保存成功理解为活动上下文已经更换。首部顺序与角色见 [记忆机制](memory.md)，导出/导入见 [管理台](web_admin.md#配置与提示资产)。

## v4.0.2 补充

media.describe_threshold默认3（1–600整数，严格大于触发），media.cache_bytes默认268435456（1048576–4294967296）。旧Prompt保留并标记合同审查：事件create和知识create无需预读，知识revoke按entry_id精读CAS，人物current上限100。图片描述为内部assistant，群工具同轮可用；普通正文从不自动群发。

### 静态牌堆与许可

牌堆不是运行时可写参数：停机编辑`<data-dir>/decks.json`、重启校验加载，用户文件整体替代包内默认且升级不覆盖。完整JSON示例、schema v1及错误见[静态牌堆配置](card_decks.md)。升级前备份该文件；管理台资产包不包含它。项目许可证为GPL-3.0-only，安装包附顶层LICENSE；依赖许可分别保留。

R402-1新增纠错说明已进入extract_common默认模板：保留failure_id，用create.corrects_failures显式修正同一候选，不允许无关成功掩盖失败。持久旧Prompt不被自动覆盖；上线前审查旧模板，变更后的工具schema仍要求显式新epoch/任务。


## v4.0.3 人格演化

新增 persona_evolution 纯文本模板，阶段首次进入冻结完整正文及revision。演化复用 extract 输出预算/超时，完整人格、schema及输出预留全部计入预算，超限整阶段skipped_budget，不截断。

## 主机时间与中文说明

默认 Prompt、工具及嵌套参数说明以中文叙述，机器标识保持原值。新模型消息及管理台可读时间按服务端主机时区显示，不按浏览器时区；存储与审计原文不重写。已有自定义模板不自动覆盖，旧工具合同须暂停空闲后显式重置上下文。详细边界与采用步骤见[时间与中文提示](time_and_prompt_language.md)。


### 单模板恢复当前默认

在“集中 Prompt”中，每个模板（包括兼容保留的模板）都有“恢复默认 模板名”按钮。默认全文来自当前安装版本的 `personaweaver/prompt_defaults.json`（服务启动时加载为 `Prompts` 使用的 `DEFAULTS`），不是数据库 revision=1，也不由浏览器硬编码。认证的 `GET /api/prompts` 为每项返回 `default_text`，不增加默认写入入口。

点击只替换该模板的编辑框，并提示“已载入默认，点击保存后生效”；有未保存草稿时需确认替换，可取消保留草稿。查看或调整文本后再点击该模板的“保存”。重复恢复不写数据库、不生成版本；正式保存才新增 revision，并按原 revision 做 CAS。冲突或保存失败保留编辑框内容，不覆盖并发保存；先复制保留草稿，刷新核对后再决定保存。

只改变该模板，其他模板、人格、历史版本和已冻结 epoch/任务/重试不变，不自动重置上下文。新保存版本仅在相应新 epoch/任务/操作首次使用时采用；兼容模板保持原有用途。恢复 Prompt 不改变工具合同迁移策略，不代表旧 epoch 可自动采用新的工具 description。
