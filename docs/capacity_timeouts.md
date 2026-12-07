# 容量、原图和执行期限

本文描述代码中的默认值与校验上限，不保证任意 Provider 具有相同能力。实际服务必须支持配置的 Responses、工具和图片合同；新目录采用当前默认值，旧配置按文末规则继承。

## 模型能力与日常目标

| 含义 | 新配置默认 | 单位与用途 |
|---|---:|---|
| model.context_window | 1048576 | 模型输入+输出硬容量，token |
| model.max_output_tokens | 393216 | 模型输出能力上界，token，不是每次生成目标 |
| rotation.target_tokens | 262144 | 日常会话预算，token；允许320000等 |
| model.max_tokens | 8192 | 普通聊天、接续、补提醒每一步实际输出上限，token |
| execution.extract_output_tokens | 32768 | 每一提取步骤实际输出上限，最大65536 token |
| execution.summary_output_tokens | 16384 | 总结每一步实际输出上限，最大32768 token |
| rotation.reserve_tokens | 8192 | 提取/控制提示预留，token |
| rotation.soft_percent / hard_percent | 75 / 90 | 相对于 min(日常目标, 模型窗口) 的百分比 |
| rotation.summary_max_chars | 12000 | 最终总结文字字符上限，独立于输出token预算 |

设 `T=min(target_tokens,context_window)`，`R=max(聊天输出,提取输出,总结输出)+reserve_tokens`。新默认 `R=40960`，软水位 `T×75%=196608`，硬水位 `floor(T×90%)=235929`。有效输入估计加 R 超过软水位请求既有提取/轮换；超过硬水位停止新增模型步骤，使用既有安全轮换/接续路径。新默认硬水位内最多194969个估计输入token，不等到1M才轮换。配置必须满足 `R+512≤硬水位`，每个阶段输出均不超过模型能力。较小模型窗口可用，但需相应降低三个阶段输出/预留。

媒体与请求体的水位独立于token百分比：累计图片张数或原始bytes超过各自配置上限的60%触发软轮换，超过100%拒绝；保守请求bytes估计超过配置请求上限的75%触发软轮换，超过100%拒绝，最终实际JSON也不得超过100%。这些媒体/请求软比例沿用产品固定策略，不冒充可编辑token水位；新默认分别是超过14.4张/14.4MiB以及30MiB的预估请求。单消息刚好24MiB仍可接纳，完整turn后触发轮换。

接纳、主会话pre-step、提取/总结pre-step、candidate seed使用相同硬预算及最大阶段预留。预留采用三个阶段最大值，避免聊天刚好填满后无空间提取。pre-step计入固定system/tools、有效history、待接纳内容与工具结果，步骤结束后的检查不会重放已执行工具。新请求实际通过 `agent/request` 选择当前阶段的 `maxTokens`，Provider HTTP字段为 `max_output_tokens`；模型catalog只声明最大能力。reasoning也消耗输出额度，8192不表示8192字可见文本，更不要求聊天写长回答。完整turn但被max-output截断的总结仍被拒绝。

tokenMeter/服务端usage与入站字符估计不等于所有路由精确分词。图片1024 token采用本地保守估计，不标成实测token；最终token计费以Provider回执为准。媒体和请求bytes预算独立执行。

## 原图与完整请求

MiB=1048576 bytes。默认单图原始16MiB、单消息原图合计24MiB；累计有效上下文默认24张/24MiB。单消息并非独立新上下文，历史图片也计入累计限制。单张/合计可以调整，单图不能大于消息总额或代码硬上限32MiB；累计图数最多600。产品额外限制包括不使用file_id时图片原始合计64MiB、单边8192px，15张及以上时单边4096px；产品发送前检查尺寸，超出明确拒绝，不替换成低分辨率。

原图base64长度为 `4×ceil(raw_bytes/3)`。24MiB原图编码为32MiB，默认完整模型JSON上限40MiB，为文字、system、工具schema/调用/结果、历史内容留余量；代码硬上限为48MiB。配置要求单消息base64再加1MiB不超过请求上限；这只是最低余量检查，不是承诺任意文字都能装下。

- 产品 `saveOriginal` 复用锁定上游的完整图片解码校验及原子内容寻址存储，不执行存储归一化。GIF、EXIF/metadata图等保持输入字节，读取继续核对sha256和尺寸。新增使用的上游只读源码入口及其依赖纳入runtime-lock。
- 接纳、pre-step和candidate seed使用保守bytes估计：2倍UTF-8消息/tools序列化长度，加逐图base64长度，再加64KiB封装余量。该预估可能较早触发轮换，不称为精确网络bytes。
- 产品 `limits.ts` 在Provider fetch前按规范化URL识别请求（scheme/host大小写不会绕过），对最终 Responses JSON 的每个input_image按顺序核对并恢复原始data URL，固定original细节；数量不一致、file_id或不可测body拒绝。随后实际JSON.stringify并计量UTF-8字节，包括文本、工具、历史图片及全部封装，超预算不会发HTTP。保守估计未覆盖的异常展开仍由此兜底。
- 不静默丢图、不压缩替换、不走Files；上游生成的临时请求变体不作为实际发送内容。对已在旧版本归一化并持久化的历史图片，不篡改历史或猜测恢复原文件。

WS入站与Python→dsh单行JSONL默认均64MiB，可配置4–128MiB，但必须容纳单消息base64加2MiB元数据；配置不一致直接拒绝。薄桥自身接收的是控制/发送指令，其客户端接收限制未盲目放大。领域工具HTTP请求仍1MiB，后台HTTP默认仍1MiB（可到4MiB），其超时与权限独立；增加图片预算不扩大这些入口。

`original_image_byte_budget_exceeded`、`context_image_budget_exceeded`、`image_dimension_budget_exceeded`、`model_request_body_estimate_exceeded`、`model_request_body_bytes_exceeded`等错误只含类别。压力记录带估计token/原图bytes/请求bytes，诊断不输出正文或密钥。预算不足走既有提取轮换；无完整快照、单输入本身超限或候选seed仍过大时明确拒绝/要求人工重置，不声称已处理或发送。

## 分层期限与所有权

| 层 | 默认 | 说明 |
|---|---:|---|
| 显式模型连通检查 | 固定8秒 | 后台合成短请求，最多512输出token；不进入业务会话，也不是长任务期限 |
| 原图HTTP下载 | 30秒 | 连接/读取超时，仅下载；与模型执行独立 |
| 模型流空闲 | 300秒 | 没有模型流进展时中止；接收进展会续期 |
| 普通执行总期限 | 600秒 | prompt/continue/remind完整一次执行，包括工具步骤 |
| 提取阶段/总结总期限 | 各1800秒 | 各阶段分别计时，不套用管理短RPC期限 |
| 管理短RPC | 30秒 | open/context/history等，不套用模型执行期限 |
| 取消确认宽限 | 10秒 | 中止后等待原RPC结算，仍不确定则终止并等待子进程退出 |

JS模型总期限到达会 `agent.cancel`，仍await whenIdle并flush；流空闲由锁定适配器watchdog执行。SDK HTTP超时为最长阶段期限加60秒，避免低层短总等待先截断；Provider自动重试关闭。Python模型RPC等待相应总期限加取消宽限；超时先调用独立的request_status/cancel_request，再等待原RPC结束。队列中的短RPC取消只取消其排队操作，不取消正在执行的模型任务；未结算执行最终kill并wait子进程退出后，才把控制交回调度器。已发出的领域工具HTTP不因模型取消提前放弃等待；本体跟踪实际领域调用，模型RPC在这些调用结算前不返回并释放scope所有权。强制退出时先撤销旧进程领域token，拒绝迟到请求，再等待该token全部已进入领域的调用结算，新进程使用新token。杀进程可能中断其它scope，其输入和任务保留未确定/失败状态，不能自动重放。

领域工具结算可能使返回晚于模型总期限；仍在执行的操作继续持有所有权，不标成可重试。现有单次平台发送等待15秒、单批最多5条，发送/领域HTTP期限与模型流期限保持独立。

这是本地执行者退出保证，不声称撤销已到远端的HTTP请求或平台发送。已落盘写入/发送账本不回滚，unknown不自动重发；提取重试继续复用既有提交回执、提示词快照和总结持久结果。冷恢复按原规则将running转interrupted/uncertain；管理员核对任务/交付诊断后显式重试或重置。模型流空闲/总期限分别记为 `model_stream_idle_timeout` / `model_task_deadline`；管理等待失败记为 `dsh_deadline_cancelled_or_process_exited`。

## 旧配置与安全应用

配置仍version4，新增字段采用加法升级。旧 `max_tokens` 保留原值并成为聊天预算；缺失的提取/总结预算各继承同一旧值，缺失日常目标继承旧context_window；缺失媒体参数保留旧5MiB/8MiB/5秒行为。已有自定义预算不会自动改成新默认。新建目录才采用本文新默认。旧值若不满足新增硬边界会明确校验失败，不静默截断修正。

普通保存预算/媒体/期限/传输要求暂停且空闲，重建受管dsh后生效；传输变化也重建平台连接。模型字段仍需“明确重置会话并切换模型”，保留旧history/人格/记忆，取消未完成旧任务，必须先完成或记录这些任务。单独修改执行预算不会改变已冻结prompt版本或重写历史；后续安全步骤使用已保存预算。备份、恢复和模型切换步骤见 [运行指南](operations.md)。

观察台区分当前有效上下文、单次历史请求和累计请求用量；缺失的 cache 分量不能当成零，完整输入与覆盖率的计算见 [请求观察](observability.md#数值口径)。
