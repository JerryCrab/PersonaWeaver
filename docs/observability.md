# 请求观察、用量与日志

## 精确证据与只读观察

`limits.ts` 恢复原图、检查最终JSON bytes后，`request-evidence.ts` 压缩并fsync实际body，再登记prepared/sending，最后将同一字符串交给fetch。凭据HTTP头不进入快照。写盘/登记失败拒绝本次请求，不补发。发送中断或取消标uncertain；写下prepared不代表服务器收到。每个实际fetch有独立attempt ID。同一turn的多次步骤、重试、提取分支分别记录，不将继承的历史当新请求。

`requests/<sha256前两位>/<sha256>.json.gz` 为私密正文，目录700/文件600；SQLite索引保存定位、关联和统计。完整snapshot/restore按整个数据目录包含此目录。读取会重新校验SHA及解压上限。只有认证后台且session归属通过检查才可取得原文。普通日志不打印正文。

`/api/requests` 查询索引、状态、usage与容量；since版本未变化时返回unchanged，不扫描原生整日志。完整body仅展开后读取。原生事件仍通过 `/api/history` 只读API分页；操作观察不创建agent、不恢复任务、不发送工具。原生日志是事件真相源，观察索引不驱动业务执行。

当前有效surface与某次历史请求不同：surface取执行边界的原生tokenMeter与媒体信息；正在流式生成时显示最近已观测边界及更新时间。每次历史请求使用该次冻结预算，不拿现今配置补旧请求。

## 数值口径

- 当前占用：原生tokenMeter有效surface；退场后下降。预留为 `max(聊天输出,提取输出,总结输出)+控制预留`。日常目标为目标与模型窗口较小值，软/硬水位分别乘配置百分比。
- 累计输入按锁定dsh normalizeUsage：inputTokens是未缓存分量；有有效totalTokens/outputTokens时完整输入=totalTokens-outputTokens；没有total时必须具备input、cacheRead、cacheWrite、output全部分量才能计入完整覆盖。缺cache分量不视为0，部分已知输入另列、不混入完整input/cache分母。计数必须是非负安全整数；total小于已知组成、完整组成与total不等、reasoning超过output等冲突整条标无效。输出仅累计有效已返回部分并显示覆盖；reasoning含在output，不重复加总。
- cache实测：仅取完整输入可得且cacheRead明确返回的同一组请求，累计cacheRead除以其累计完整输入，不平均百分比；分母为0显示不可得。cacheWrite只属输入，不算命中。示例input=20/read=40/total=120/output=20，完整input为100、命中40%；没有total且缺write时只显示已知输入60，不能算66.7%命中。
- 本地前缀估计：同session相邻真实请求，模型/请求选项与工具一致，逐条比较消息前缀；按估算token加权。首请求/换模型/工具不一致显示无基线；不保证服务器缓存仍存在。
- 每消息本地 `local-char-v1`：CJK按字符，其余约4字符/token；图片每张1024的本地保守估计，不按base64或bytes换算token。PNG/JPEG读取分辨率，其他格式尺寸不可得。图像估计按内容缓存。工具/请求封装开销另列。这是兼容估算，不是逐图计费。
- 图片数量/原图bytes/JSON bytes独立水位，优先显示最接近限制。软水位不是任务完成率；实际job phase/status另列。

## 输出与日志边界

流式输出以完整 Unicode 码点分片，用 UTF16 offset 幂等追加；最终非法 Unicode 拒绝写入。展开完整输出可独立刷新，不重复读取原图 body。原生工具结果只关联同一步骤的最后实际 attempt，不给较早失败尝试重复记账；不能从未返回的数据补造隐藏推理。

普通 Python 日志只记录固定类别与错误类型，不记录聊天正文、图片或凭据；受管 dsh stderr 不直接转发。`runtime_diagnostics` 保存必要的状态和关联元数据。SQLite 输入与记忆、dsh 原生日志、本地附件、压缩请求正文及备份仍是私密数据，不能把普通日志脱敏理解为运行目录无敏感内容。

`verify-requests` 只读核对请求 hash 和制品完整性，输出计数。故障排查先看请求 status、任务状态和真实交付回执，再按需展开正文；prepared 不等于服务器收到，assistant 不等于外发，unknown 不自动重试。运行命令见 [运行指南](operations.md)，界面与历史分页见 [Web 管理台](web_admin.md)。
