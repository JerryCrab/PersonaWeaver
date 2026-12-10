# 记忆与上下文机制

## 召回与退场

每个作用域的当前 session 对应一个 epoch。记忆存在业务数据库，实际模型上下文保存在 dsh；装载账本记录哪些版本目前有效。消息默认逐条处理、逐条词法召回。后台配置可以降低词法召回频率，人物规则和变更处理仍独立执行。

人物第一次实际进入处理时记录身份，装载完整当前画像，包括明确标识的 legacy 段落；只有 @ 或引用不触发。首次没有画像也记录身份，之后建立画像会在安全边界装载。人物仅在内容/版本改变时重载，不因距离远重载。新 epoch 不自动装回上一 epoch 的所有人物。

事件与知识使用 `tokenizer.py` 的确定性词法：NFKC、大小写归一、技术词、中文双字与短语；单汉字不独立召回。索引读取同一作用域的当前真实仓储快照，事件过滤 active、知识过滤 active/disputed；按文本和关键词重合评分，关键词权重更高，稳定 ID 决定同分顺序。当前每次词法召回重建本域索引，简单且一致，但不是大型语料的性能保证。时间区间接口保留交集过滤。它不是向量或语义检索。

同一有效版本不重复追加。知识条目使用内容摘要判断变化，其他条目更新导致的作用域 revision 增长不会使全部知识重载。事件/知识再次被召回且离装载位置过远时，先使旧实例退场，再追加新实例。距离优先看 tokenMeter 当前 surface 节点之后的 token 数，另有消息数阈值；最近命中时间只作统计，不重置距离。token 位置是估计或基于实际 usage 校准的位置，不宣称精确 Provider 分词。

受授权的模型提取写入/撤销使用同一仓储 outbox。删除/失效的版本退场，不因旧关键词或重启再次装回。退场通过 runMaintenance 的空 user replacement 完成，保留追加日志；更新/删除另追加无旧正文的更正提示。历史 assistant 或工具结果可能仍含旧事实，单节点退场不等于彻底遗忘或隐私擦除。

## 安全边界与恢复

SQLite 先写装载计划，dsh 用 operation/instance ID 执行并 flush，再确认账本。首轮的记忆与群消息通过 pre-step 同批接纳，固定 system 必须最先进入 surface；其后的空闲维护在触发消息前完成。定时召回只在当前空闲位置追加，不回头插入，也不发起模型请求。

flush/IPC 确认失败保留未确认计划，恢复核对日志中相同实例再继续。模型请求冻结前检查当前 outbox 游标；已冻结请求不改写。运行中模型提交会阻止旧视图的后继请求和发送账本认领，原输入记 uncertain，空闲后收敛最新记忆；不会自动重放输入或重发消息。后台自动恢复失败最多尝试 3 次、间隔 30 秒，错误在上下文页显示；新输入可重新尝试幂等收敛，或暂停空闲后显式重置上下文。连续提交导致超过 8 次收敛循环时失败关闭，等待下个边界。

人工重置/配置切换递增 epoch/generation，旧账本实例退役、未完成装载计划取消，旧 session 无法继续请求或发送。已经确认的计划删除 SQLite 中的正文副本，仅留节点和版本元数据；未完成计划为恢复暂存正文。dsh 离线日志、观察消息、媒体、备份仍按原保留边界存在。


## 模型可见内容与人格

`personaweaver/context_payloads.py` 是模型可见白名单入口。数据库及内部装载描述保留全部版本、归属、实例、操作与CAS信息，正文只输出 memory_type、稳定ref和业务字段。事件保留语义起止时间、参与者、总结与entries业务JSON；人物/知识保留 category/text/basis/status（含disputed）。普通阅读不含数据库revision、更新时间、scope或索引关键词。提取read额外保留revision、entry_id、in_current、写入schema字段、部分知识的write_id与说明；服务端仍检查完整读取版本和删除代次。未知数据库列不会自动进入模型正文；entries本身是既有开放业务JSON，不重新概括其内容。

首次pre-step、空闲reconcile、轮换seed共用 `context-payload.ts`。退场定位使用source中的memory_id与instance。内部原记录hash与模型投影hash分开；仅内部字段变化不会无谓替换模型中的相同内容。

新首部顺序：集中可编辑context_protocol → 六项核心人格 → 服务端冻结bot/scope/adapter。人格render不再附加协议。前session总结是独立低信任user消息，先于记忆和聊天，绝不升级为system授权。提取/总结控制消息附加父epoch冻结的角色限制（不声称修改已继承的system首部），实际阶段和发送guard仍由程序决定。模板保存及资产导入不重写同版本已冻结head/job；新epoch才更换首部。


聊天与记忆分别使用显式白名单。平台内部仍保留完整bot_id/scope_type/scope_id、聚合text及segments用于鉴权、去重、检索和数据库；agent_runtime/plugins/context-payload.ts::chatPayload只投影模型所需字段。group头data保留sender_id/sender_name、message_id、timestamp、必要mentions/reply_to及白名单reply_snapshot；bot/scope归属仅由冻结system环境提供。真实mention对象等于bot ID时仍原样保留；自然正文中出现字段名称或ID也不删除。

正文按片段顺序表达为chat_text、原图image、chat_mention、chat_reply或chat_segment。同一输入有文本segments时不再重复聚合text；规范data.text和扁平text均支持。有意重复的两个文本片段仍是两个片段，不用set去重。已有mention/reply片段时头不重复聚合字段；引用快照的历史正文与本轮正文是不同语义，不视为重复。

无文本segments且聚合text非空时才启用一次兜底：空segments时只输出兜底正文；有非文本segments时追加在其后，头部text_placement标aggregate_fallback_after_segments_order_unknown，明确无法还原原始位置。纯图/多图不生成伪正文。锁定dsh会在原图前附加图片描述标签，这是运行层标签；真实HTTP图像字节仍经恢复为原始图片。

input_seq从模型正文移至原生source（pw-chat/pw-continuation）。fork按pw-chat身份划定输入区间，remind用最后一个pw-chat提交边界，continue不重复装载原聊天；轮换完整复制source。历史显示原生source用于诊断，但请求正文不含内部输入序号。


## 原图与历史

未达到描述阈值的原图在首次聊天原位置进入历史一次，后续请求从本地附件内联同一原字节；不使用 Files、file_id 或 inspect_image。人工重置不引入旧图片，自动轮换保留完整尾部中的原图与工具配对。普通 assistant 是内部文本，不代表人类发言或平台已发送。历史退场原文仍可在私密日志中读取，见 [请求观察](observability.md) 与 [管理台](web_admin.md)。

## 后台提取与主动更新

在后台“后台提取任务”选择机器人和群/私聊域，先确保该域已有一次完整处理的消息。填写更新意图后受理任务：

- `all`：在同一个分支依次处理事件、人物画像、知识。
- `person`：仅处理指定稳定人物 ID 的画像。目标必须是该域已知人物，不能凭昵称猜账号。
- `knowledge`：仅处理该域知识，不要求先生成事件。

返回 job ID 表示任务已持久受理，不表示记忆已更新。暂停时受理的任务排队，重新启动接纳后执行。页面“查看任务”显示真实状态、快照截止点、当前阶段、各阶段结果及提交 revision。失败或 interrupted 可显式重试；不会自动无限重试。失败可能已有部分提交，这些修改会继续有效。

主模型也能调用 `request_memory_update(kind, instruction, target_person_id?)`，kind 只允许 person/knowledge。工具立即返回 ID，包含该调用和结果的 turn 完整结束后固定快照。更新意图不被当成人类自述；他人为某人提出称呼，不能自动变成那个人的偏好。

同域写任务串行，全局最多两个提取工作线程；主输入仍使用独立的四个工作线程。每个提取阶段默认总期限 1800 秒，流空闲期限 300 秒，均由 execution 配置控制。任务使用父会话相同模型、路由、工具定义和本地原图附件，不在子会话首部追加其他 system 身份。后来的父会话消息不会自动进入已固定的分支。

## 阶段和提交

事件阶段只写 event，人物阶段可写 profile，知识阶段可写 knowledge。Python 再检查子 session、父 session/generation、域、阶段、读取版本及删除代次。主模型直接写记忆、子模型发群或跨阶段写入均被拒绝。

阅读支持有界浏览、精读和描述句词法搜索（仅event/knowledge）；搜索不授予写凭证。事件仅create无需预读，由服务端生成ID；知识单条create无需预读，revoke必须按entry_id精读并带聚合revision。人物维持精读+CAS完整更新，current上限100，历史entry_id不丢失。详细参数、错误恢复和示例见[工具合同](tool_contracts.md)。

内容提交、幂等结果和任务提交回执在同一SQLite事务内完成。写错误持久记录，未解决失败不能被no_change掩盖；修正成功可继续。阶段committed要求真实提交；失败时区分failed/partial并保留已提交结果。无提交不等于合法无变化。

人物和知识保留原领域分类、依据、状态、长度和容量约束。新正文里的 `[人物:ID]` 标记和事件参与者检查授权身份；程序不能确定任意自然语言指代和事实真实性。Prompt 要求区分本人自述、他人转述、机器人确认发送、内部 assistant 文本、工具记录和已有记忆，不把内部文本当成人类陈述。无来源设计不支持数据库精确追溯某条记忆的原话或全部派生事实。

## 恢复与通知

SQLite 保存 job、父子绑定、输入序号、快照游标/版本快照、阶段、读取版本与提交回执；dsh 保存分支完整历史。人工任务受理时，固定所选输入最近一个已完成 turn 的持久游标；若该输入尚无完整 turn，等待首次完整结束。普通 turn 进行中不会截取半轮；补提醒进行中使用已完成的普通 turn，补提醒完成后受理则包含完整提醒 turn。提醒内的模型工具请求始终包含该调用及返回值所在的完整 turn。fork 校验游标只能是同一输入的普通/受管提醒完整结束，不能越过下一条人类输入，也不能指定任意事件；重启沿用已固定游标。固定快照后 flush 分支，再开始模型步骤。重试使用同一子 session 和快照，已完成阶段跳过；未完成阶段追加恢复说明和已提交结果。丢失工具回执后按 operation ID 返回原结果；已经提交的内容不因请求断线回滚。

进程启动将正在执行的任务标 interrupted，等待后台显式重试。模型没有调用阶段完成工具、调用失败、运行期限耗尽或运行日志不可恢复时不会假报完成。持久日志严重损坏时重试可能继续失败，需要核查日志/备份；不会偷偷新建分支并重放所有写入。人工上下文重置使旧 generation 的任务取消，旧子分支不能再写；旧审计日志仍保留。

成功/失败通知从真实阶段和提交回执生成，以 job/attempt/status 去重，在主会话空闲维护边界追加并 flush，不唤醒模型、不发群。通知写入不确定时可重放，不重复有效通知。后台可先看到任务状态而主会话通知仍 pending。记忆刷新走共用 outbox，在下一安全边界更新已装载内容，不重置主 session。complete 表示阶段和仓储提交确认，不表示外发通知、平台送达，轮换任务还须总结已保存且新seed检查通过，见 memory.md。


## 总结与安全轮换

默认 soft=75%、hard=90%，相对于 min(rotation.target_tokens, model.context_window)。协调器在输入前计入待接纳文本、图片、固定工具和回复/提取提示预留；Node 在每一真实模型步骤前复核。tokenMeter 基于估计与可获得usage，低报usage不能压低有效surface估计。媒体数量和字节可先于token触顶。每scope队列有界，满时明确拒绝；单输入本身超过容量明确未处理，不静默裁图。

soft 合并为该 epoch 唯一轮换任务；单scope仅一个提取任务运行，主会话继续服务。固定完整快照 S，分支沿用相同人格/模型/十工具，依次 event→profile→knowledge→summary。总结读取截至 S 的全部可用主上下文（包括前次总结），不把提取工具过程或内部assistant当成人类发言。它不能发群或写记忆；TS与Python均拒绝并给出角色/阶段原因。

锁定 dsh stock compaction 带编码身份且直接重写旧主surface，不启用。实现复用原生loop、tokenMeter、runMaintenance、session日志和flush。总结普通assistant输出须非空、完整停止、未截断且在字符上限内；成果保存来源session/epoch/S、bot/scope/job、模板/结果版本和digest。数据库提交失败可从原子日志恢复同一成果，不重跑已完成记忆阶段，也不重复调用模型生成已经保存的总结。

总结与提交均确认后才短暂阻止旧scope接纳。在已闭合步骤与发送结算处取 E，重建 T=(S,E]：保留原角色和完整工具call/result配对；原图引用共享本地附件store，逐张校验可读和字节；重映射turn和日志序号。旧请求usage留在原审计日志，不能成为新前缀计量基线。旧新定位映射与seed checkpoint持久保存。

新的顺序为冻结system（协议→人格→环境）→一个当前总结→最新记忆依赖→已处理尾部→新输入。依赖保守取旧装载集合与已发言人物，读取当前revision；删除项不回流。新记忆必须先于依赖聊天。总结不是system授权，不能替代原图或保证保留精确图片细节；多轮只安装最新总结。

步骤间hard触顶时，原生pre-step拒绝产生带持久预算标记的blocked闭合turn。尚未入模型的输入保持排队；已发生工具调用的输入登记续接意图，原call/回执作为尾部历史导入，轮换后只追加续接指令，不能重放原输入或已执行工具。补提醒也使用同一暂停合同：原group已执行，提醒即使未入模型也只登记续接；原require义务及confirmed/unknown状态保留，提醒计数不清零。续接预算仅计新续接指令，不把尾部已有原图再次计为新输入。

未接纳的输入以queued/hard_watermark_unadmitted等待轮换；已接纳的输入以queued/hard_watermark_continuation和input_continuations.waiting标记，恢复不能重新投递原输入。没有可用完整S时转为uncertain/budget_no_snapshot_manual_reset；已接纳者的续接标记为manual_reset_required，未履行义务仍pending，停止自动模型重试。需管理员全局暂停、等待空闲、核查后明确重置上下文；重置将这些输入标failed、续接标cancelled、pending义务标forbidden，旧日志/回执/记忆保留，之后只处理新接纳输入。

候选尾部仍超限时rotation=failed/candidate_budget_exceeded，保留旧指针、排队输入、原工具结果和回执，不截断seed。可核查配置/容量后显式重试；若无法合法容纳则人工明确重置。总结失败同样不能伪报轮换成功。轮换恢复任务先持久受理，再提交queued/续接标记，不留下已排队却没有恢复任务的窗口。Node预算标记已flush但Python未收到结果/尚未保存暂停事务的崩溃窗口，按原不确定执行合同将running输入置uncertain，不自动重放；需人工核查/重置，不能承诺自动续接所有跨进程窗口。

候选通过预算、附件、配对检查并flush后，实际关闭重开验证日志，并比较完整deriveMessages角色/正文/工具结果surface哈希一致，然后以(old epoch,generation,session)做CAS。事务内再次检查memory outbox游标；有并发版本变化则失败并要求重新构建候选。CAS前崩溃恢复checkpoint；CAS后不重复递增。旧generation的发送/写入拒绝。候选失败不回滚已落盘日志，保留审计；明确重试创建新候选，重新读取最新依赖。


## 兼容与限制

父子会话、各阶段注册相同十工具，实际权限由两端 guard 决定。旧工具定义或首部不兼容时在请求前阻断，不靠重试绕过；跨格式升级见 [运行指南](operations.md#上下文格式升级)。写工具字段、CAS与独立阶段权限见 [工具合同](tool_contracts.md)。

总结可能损失纠正、矛盾、时间、指代和图片细节。结构、账本与原图传输验证不等于真实模型提取或视觉质量保证。记忆不保存逐事实来源图，不能精确追溯所有派生事实；重置不是隐私擦除。


## v4.0.2 多图生命周期

单条规范化消息实际图片位置数大于media.describe_threshold（默认3）才触发：3张保留原图，4张进入描述；不合并不同消息，相同图片的不同位置有不同不透明ID。输入本身超硬限制会明确阻塞，不截断、不假称完成。

宿主在该轮要求普通assistant逐ID描述全部图片。群回复工具保持可用，同轮可以正常群发；群工具内容不能充当描述完成凭证，普通assistant不自动外发。完整轮次及描述覆盖确认后保存description_committed，runMaintenance仅去除原图块、保留对应占位符及原正文与描述，flush后才确认placeholders_committed。失败重试同一退场意图，不重新调用模型、不重发群工具。描述遗漏/取消/错误不会移除图片，后台显示明确错误并保留恢复信息；错误尾轮不会伪装成正常轮换。

只有本条多图新增的软压力可以延后；已有软压力与所有硬预算继续生效。接纳前检查历史与新图片组合，15张起尺寸上限从8192收紧到4096，仍执行图片数量/字节、token、输出预留和最终请求JSON限制。描述退场后重新测量，低于软水位保留当前epoch，仍超则触发现有提取/轮换。

read_image返回本epoch真正图片块，本轮完成后以原ID退场。仅主会话可调用；回读不外发。内部描述不保证模型正确识别图像，覆盖校验只证明各ID有文本，不是视觉事实真实性验证。

图片journal位于运行根下dsh/media-v402/journal.json（version=1），记录图片ID、附件引用、输入状态与释放意图。缓存容量media.cache_bytes默认256MiB，状态页显示登记占用。只有新epoch已安装并持久提交、旧epoch停用、提取/恢复任务结束后，media_cleanup账本安排幂等回收；失败保留缓存，重启补偿或暂停空闲后显式重试。手动重置也登记回收意图，先持久安装新的空原生会话再释放旧附件，不调用模型。只删本功能创建并登记且无有效引用的附件对象；共享附件最后引用释放才删除。既有未登记文件不扫描删除。

原图片可能仍存在于inputs载荷、dsh历史日志引用、model_requests对应的请求快照或用户备份。此版本不清理这些既有审计副本，缓存回收不等于全介质擦除。历史预览附件已回收时返回attachment_not_retained与[image:expired]占位提示。

### 新增失败隔离

事件/知识create失败保留独立failure_id。新调用明确用corrects_failures关联原失败候选；成功仅解决列出的当前任务/阶段/工具失败，不同候选成功或旧提交回执重试不能清除。纠错再次失败须保留旧ID并收集新ID；未解决时complete被拒绝。详见[工具合同](tool_contracts.md)。


## v4.0.3 人格演化

压缩链路扩展为 event→profile→knowledge→summary→evolution→候选冻结/切换。演化失败不撤销已保存摘要；无摘要的单类提取不触发。见 [人格演化](persona_evolution.md)。
