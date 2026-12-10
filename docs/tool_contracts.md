# 发送与记忆工具合同

生产工具全集为 send_group_message、request_memory_update、read_memory、apply_event_memory、apply_profile_memory、apply_knowledge_memory、complete_memory_stage、read_image、draw_cards，共九个。实际 wire 按名称排序，父子、各提取阶段相同；执行 guard 决定权限，不能靠改 schema 切权限。完整定义见 `agent_runtime/contracts/product-tools.json`。

## 单条和批量发送

普通发送只填 `{"text":"收到"}`。明确需要引用时加 `reply_to_message_id`；需要指定回应关联时加 `responding_to_ids`，它是输入消息 ID 列表，不是用户 ID，不生成 mention。省略或空关联列表只关联该域正在执行的输入，绝不替排队消息履约。confirmed 满足该义务；unknown 停止补答；failed 仍允许该输入最多一次 require 提醒。

批量示例：`{"messages":[{"text":"第一条"},{"text":"补充说明","reply_to_message_id":"input-7","responding_to_ids":["input-7"]}]}`。不得混用顶层 text 与 messages。批次 1–5 条；每条 text 为 1–2000 字（非空白），reply ID 1–200 字，responding 列表最多 50 个不重复的 1–200 字 ID。整批参数先校验，后续条目无效时一条也不发。

Adapter 按位置逐条发送。结果含 batch_id、status、all_confirmed 与 items（position、delivery_id、status、可获得的平台 message_id / host_accepted）。仅全部 confirmed 时 all_confirmed=true；已确认后失败为 partial，有任何 unknown 为 unknown。未开始的剩余项 cancelled。明确失败、发送超时/断线或重置阻止后续项；OlivOS 已明确宿主接纳但缺少平台回执的 unknown 项，可继续下一条独立消息，仍不宣称确认。宿主抛异常或接纳不明则停止。

每条 operation 固定、持久去重；同 operation 不同参数拒绝，同批重试仅返回已有回执，不补发失败/unknown/取消项。冷恢复把执行未决项转 unknown，未开始项取消。人工若另发新 operation 是一次新的外发决定，应先核对已有逐项结果。NapCat reply 为 OneBot reply 段；OlivOS 使用 OP reply 段。两者都不会把 responding 列表转为 @用户。普通 assistant 文本不外发，子分支、forbid、失效 generation 和陈旧记忆游标仍拒绝发送。

## v4.0.2 记忆合同（版本 2）

主会话读记忆、读图、抽牌与按策略群发；提取子会话只在相应阶段写记忆，不能群发、读图或抽牌。所有角色保持同一十工具 schema，TS guard 与 Python 再次校验。

| 工具 | 参数与前置条件 | 结果与错误恢复 |
| --- | --- | --- |
| apply_event_memory | action=create、value：summary、period_start、period_end，及可选 participants/keywords/entries；无需预读、ID、revision | 服务端生成新ID；禁止apply/update/merge/delete/revoke及状态字段绕过。时间必须有依据。 |
| apply_profile_memory | 先按人物ID精读（新人物也先读 revision=0），再传id/expected_revision/value；apply完整保留历史，delete沿用撤销机制 | 聚合CAS；current active/disputed最多100，entries最多1000；active current preferred_address最多1。冲突后重读合并。 |
| apply_knowledge_memory | create传单条value(text/category/basis/keywords)，纠错可另传corrects_failures，无需预读；revoke传entry_id/expected_revision，须先精读此entry_id | 返回条目ID和所属聚合revision。仅追加或撤销，历史文字、类别、依据、关键词不可改写；纠正分两次操作，非原子。 |
| complete_memory_stage | committed表示存在真实提交；no_change表示零提交且没有未解决写失败 | 返回实际提交数。未解决错误拒绝阶段完成；任务失败时标明failed/partial。修正成功可继续，错误不永久锁死阶段。 |

每个工具调用使用宿主稳定 operation ID。同一调用重复投递返回原结果；不同参数复用 operation 拒绝。不同调用产生相同语义内容不属于幂等去重。知识撤销校验精读凭证、scope与聚合revision；其他条目追加造成版本变化时也必须重读，不自动使用最新版本。底层历史迁移/维护接口不向模型暴露。

业务错误白名单包括 read_before_write_required、revision_conflict、unsupported_action、target_not_found、unresolved_write_failure、commit_operation_conflict，并返回下一步建议，不泄漏原异常或私有字段。写入尝试保存在 memory_write_attempts，后台任务页显示提交及未解决失败。

### 新增失败候选的显式纠错（R402-1）

事件/知识create失败返回`detail.failure_id`（`mwf_`加64位十六进制摘要），该ID也进入dsh可见的工具错误文本及任务失败记录。它是宿主生成的失败关联标记，不是记忆ID、精读凭证或模型自定义候选ID。失败登记在写事务释放前提交；完成阶段不能越过尚未登记的失败。

修正**同一失败候选**时，在新的create调用传`corrects_failures:["返回的failure_id"]`，允许不同tool call/operation。此可选数组含1–20个ID，只接受当前任务、阶段、写工具尚未解决的失败。关联存在性与权限由服务端验证；事实是否属于同一候选仍由提取者根据原始上下文负责，不能用无关事实冒充修正。

无关B成功不会解除A失败；同operation回执重试也不解除其他失败。纠错提交与所列失败解除在同一事务内完成。若纠错失败，旧失败仍未解决，新的错误也返回自己的failure_id；下一次成功纠错须显式列出这些相关失败ID。非法/外任务/外阶段/已解决ID拒绝，不能把不存在的ID当作已处理。没有“忽略全部失败”的完成捷径；无法修正则保持failed/partial。

`complete_memory_stage`遇未解决失败返回`unresolved_write_failure`及最多20个`failure_ids`，用于恢复丢失的错误关联；先修正这些再检查剩余失败。新create省略corrects_failures。知识revoke和人物写入不接受此新增纠错字段，继续按目标ID及精读revision纠错。旧未完成任务中尚为`target=create`的未解决记录会获得独立可纠错ID；已经错误标记resolved的历史记录无法仅凭账本判断内容是否真的修正，本补修不自动改写已完成历史任务。


## 阅读与描述搜索

- 浏览：`{"kind":"event","offset":0}`，每页有界概要。
- 精读：`{"kind":"knowledge","id":"kn_…"}`；知识id=scope仍可只读浏览旧聚合，撤销必须精读具体条目。
- 搜索：`{"query":"之前讨论的猫咪喂养","kind":"event","limit":8,"offset":0}`。kind省略搜索event+knowledge；query与id互斥，profile+query拒绝。query去空白后1–2000字，limit为1–50整数。

搜索与自动召回复用同一中文分词、关键词权重、有效状态过滤、作用域隔离和稳定ID排序。类型过滤先于limit；搜索不授予写凭证、不改变recall_loads。返回kind/id、片段、事件时间或知识类别、truncated、has_more/next_offset；分页是实时结果，跨页期间不保证快照。无命中返回空列表，不生成事实。提取分支限制在快照可见ID及自己的已提交记录内。查询会重建词法索引，不是完全无数据库写入，也不是向量语义搜索。

## 可执行参数示例

以下是工具参数；宿主补充operation/session，不由模型自报身份。

```json
{"action":"create","value":{"summary":"[人物:p]讨论猫咪喂养","period_start":"2026-01-01","period_end":"2026-01-01","participants":["p"]}}
```

这是apply_event_memory的直接新增。人物先`read_memory(kind=profile,id=p)`；若revision=1且已有feeding条目，apply时保留它，再追加宠物名字条目：

```json
{"id":"p","expected_revision":1,"value":{"entries":[{"entry_id":"feeding","category":"identity","text":"照料猫咪","basis":"self_report"},{"entry_id":"pet-name","category":"identity","text":"猫咪名字是小白","basis":"self_report"}]}}
```

知识create：`{"action":"create","value":{"text":"合成词语定义","category":"term_definition","basis":"definition","keywords":["词语"]}}`。读取返回的entry_id后，以当前revision撤销：`{"action":"revoke","entry_id":"kn_…","expected_revision":2}`。描述搜索获得ID后再精读；搜索结果不是写凭证。若撤销提示revision_conflict，精读并核对后重试；不能调用no_change掩盖失败。动态ID和revision以真实回执为准。

## read_image 与 draw_cards

`read_image({"image_id":"img_…"})` 仅主会话按本scope/epoch有效ID读取一张图片，返回实际image块；不接受路径或URL。回读经硬预算校验，本轮结束后退为同ID占位符。未知、过期或跨域ID明确失败，过期不重新下载。

`draw_cards({"deck_name":"daily","count":2})`：仅主会话；deck_name可用启动目录中的牌堆ID、名称或别名，count为1至所选牌堆卡牌数的整数。系统随机、单次无放回，普通牌返回文本；仅配置正逆位的牌独立等概率返回正/逆及相应释义。结果含deck_id、deck_name和有序cards。工具不外发，同operation恢复先返回持久回执，不因重启后改牌堆而重抽。未知牌堆/数量越界明确报错，不回退。

固定配置路径为`<data-dir>/decks.json`，停机修改后重启生效；存在时整体替代安装包默认目录，升级不覆盖用户文件。schema v1、字段约束、完整普通牌堆示例和错误见[静态牌堆配置](card_decks.md)。默认22张大阿卡纳结构参考OlivaDiceCore，释义由本项目独立编写，不宣称与原释义完全一致，未复制AGPL文本。


## v4.0.3 人格演化

新增 apply_persona_evolution：只在压缩后的 evolution 阶段，一次原子批量、每类至多2项、总计6项；完整合同及终态见 [人格演化](persona_evolution.md#工具合同)。

## 主机时间与中文说明

默认 Prompt、工具及嵌套参数说明以中文叙述，机器标识保持原值。新模型消息及管理台可读时间按服务端主机时区显示，不按浏览器时区；存储与审计原文不重写。已有自定义模板不自动覆盖，旧工具合同须暂停空闲后显式重置上下文。详细边界与采用步骤见[时间与中文提示](time_and_prompt_language.md)。
