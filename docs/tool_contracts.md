# 发送与记忆工具合同

生产工具全集为 send_group_message、request_memory_update、read_memory、apply_event_memory、apply_profile_memory、apply_knowledge_memory、complete_memory_stage，共七个。实际 wire 按名称排序，父子、各提取阶段相同；执行 guard 决定权限，不能靠改 schema 切权限。完整定义见 `agent_runtime/contracts/product-tools.json`。

## 单条和批量发送

普通发送只填 `{"text":"收到"}`。明确需要引用时加 `reply_to_message_id`；需要指定回应关联时加 `responding_to_ids`，它是输入消息 ID 列表，不是用户 ID，不生成 mention。省略或空关联列表只关联该域正在执行的输入，绝不替排队消息履约。confirmed 满足该义务；unknown 停止补答；failed 仍允许该输入最多一次 require 提醒。

批量示例：`{"messages":[{"text":"第一条"},{"text":"补充说明","reply_to_message_id":"input-7","responding_to_ids":["input-7"]}]}`。不得混用顶层 text 与 messages。批次 1–5 条；每条 text 为 1–2000 字（非空白），reply ID 1–200 字，responding 列表最多 50 个不重复的 1–200 字 ID。整批参数先校验，后续条目无效时一条也不发。

Adapter 按位置逐条发送。结果含 batch_id、status、all_confirmed 与 items（position、delivery_id、status、可获得的平台 message_id / host_accepted）。仅全部 confirmed 时 all_confirmed=true；已确认后失败为 partial，有任何 unknown 为 unknown。未开始的剩余项 cancelled。明确失败、发送超时/断线或重置阻止后续项；OlivOS 已明确宿主接纳但缺少平台回执的 unknown 项，可继续下一条独立消息，仍不宣称确认。宿主抛异常或接纳不明则停止。

每条 operation 固定、持久去重；同 operation 不同参数拒绝，同批重试仅返回已有回执，不补发失败/unknown/取消项。冷恢复把执行未决项转 unknown，未开始项取消。人工若另发新 operation 是一次新的外发决定，应先核对已有逐项结果。NapCat reply 为 OneBot reply 段；OlivOS 使用 OP reply 段。两者都不会把 responding 列表转为 @用户。普通 assistant 文本不外发，子分支、forbid、失效 generation 和陈旧记忆游标仍拒绝发送。

## 三个独立写入工具

`apply_event_memory` 只允许 event 提取阶段；`apply_profile_memory` 只允许 profile 提取阶段；`apply_knowledge_memory` 只允许 knowledge 提取阶段。主会话和其他阶段不得调用。每个工具的 description 都明确这些限制，每个 parameters 都有自身完整 value 字段结构。旧统一写工具已移除，没有可调用别名。无需 kind 参数，不使用跨 kind 的 oneOf/anyOf/条件 schema；七工具始终完整注册，按名称稳定排序。

共享字段为 id（1–200 字）、expected_revision（非负整数，拒绝布尔）、action（默认 apply）及本工具具体类型的 value。id/revision 必填。apply 时 value 必填，delete 时 value 必须省略；仅事件工具支持 merge，此时 value/sources 必填。条件必填由工具字段 description 明确说明并由 Python 检查，不依赖 Provider 解析条件 schema。未知字段拒绝，不能通过提交 kind 或其他类的 value 转换工具权限。

| 工具 | value 的完整内容类型 | action |
| --- | --- | --- |
| apply_event_memory | 必填 summary、period_start、period_end；可选 participants、keywords、entries、extraction_status、memory_status | apply/delete/merge |
| apply_profile_memory | 必填 entries（category/text/basis 必填，entry_id/status/in_current 可选）；可选 display_name、clear_legacy | apply/delete |
| apply_knowledge_memory | 必填 entries（category/text/basis 必填，entry_id/status/keywords 可选），id 只能为 scope | apply/delete |

`personaweaver/memory_contract.json` 定义字段、枚举、默认、容量和规则；`memory_contract.py::write_schema` 生成三个具体参数 schema，`normalize_write` 校验后转入同一仓储/CAS/幂等事务。生产工具定义与生成结果由测试逐字段核对。每个阶段 Prompt 附本工具的完整 schema、规则和合法示例，不让模型根据 kind 猜 value 形状。

合法调用示例（下面是参数，不是聊天管理指令）：

```json
{"id":"e-1","expected_revision":0,"value":{"summary":"团队确定周五演练","period_start":"2026-12-01","period_end":"2026-12-01","participants":["p"]}}
```

上例用于 apply_event_memory；event summary 1–8000 字，日期为可比较的 ISO date/datetime，结束不早于开始；participants 最多 100 项、keywords 20 项、entries 200 个 JSON 对象。默认三列表为空、extraction_status=complete、memory_status=active。

```json
{"id":"p","expected_revision":0,"value":{"entries":[{"entry_id":"p-name","category":"preferred_address","text":"小明","basis":"self_report"}]}}
```

上例用于 apply_profile_memory；人物 ID 必须在任务身份集合内。当前 active/disputed 最多 10 条、active preferred_address 最多 1 条；alias/preferred_address 正文最多 40 字。默认 status=active、in_current=true、clear_legacy=false，display_name 省略保留原值。

```json
{"id":"scope","expected_revision":0,"value":{"entries":[{"entry_id":"k-term","category":"term_definition","text":"演练指上线前模拟","basis":"definition","keywords":["演练"]}]}}
```

上例用于 apply_knowledge_memory。人物/知识 entries 最多 1000，text 1–160 字；category/basis 完整枚举及知识配对见实际 schema/rules，知识 keywords 默认空。所有已有 entry_id（含历史）都必须保留；撤销用 status=revoked，人物还用 in_current=false。新 entry_id 省略会生成 UUID，后续必须沿用。完整替换不是丢弃历史条目。

三个工具均可用 `{"id":"对应目标","expected_revision":1,"action":"delete"}`（知识 id 必须为 scope）。必须先读取且目标存在；event 标 deleted 并保留原内容/历史，profile/knowledge 撤销既有条目，profile 还清除当前 legacy 段落。

事件合并示例：

```json
{"id":"merged","expected_revision":0,"action":"merge","sources":[{"id":"e-1","expected_revision":1}],"value":{"summary":"合并后完整内容","period_start":"2026-12-01","period_end":"2026-12-02"}}
```

sources 只能是 1–20 个不同事件 ID/revision，不能含目标自身；必须先读源和目标，源撤销与目标写入同事务提交。sources 是操作目标，不是来源证据图。迁移历史不因新字段约束改写，旧事件撤销仅改变状态；新内容仍须满足当前 schema。

dsh guard 和 Python 执行端分别检查角色/阶段；Python 还检查持久阶段关闭、当前绑定及 generation。权限失败在写入前发生，不产生记忆/outbox/成功提交回执。模型可见错误形如 `memory_write_denied: actual_role=extract actual_phase=event required_role=extract required_phase=profile reason=phase_write_denied`，而不是笼统 HTTP 403 或伪成功。主会话、错阶段、stage_closed、inactive_extract_binding、stale_job_binding 明确区分；不要盲目重试，应等待合法新绑定或未关闭的对应阶段。

旧四/五工具或任何与当前七工具内容、顺序不同的 epoch 均在 Provider 请求前阻断，需后台显式人工新会话。实际身份/事实仍不能由数据库证明；撤销不擦除其他派生事实、离线日志或备份。
