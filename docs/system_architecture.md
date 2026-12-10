# 系统架构

Python `Application` 是唯一业务协调者，拥有数据目录 `writer.lock`、SQLite、配置、平台连接、输入工人、异步循环和受管 Node 进程。Node/dsh 负责原生 session 日志、模型与工具循环。Web 管理台通过领域服务管理状态，不构造伪聊天执行控制。

## 输入到交付

NapCat 正向 OneBot WS 或 OlivOS 薄桥 → 身份/scope/adapter 校验、忽略自身消息及平台 ID 去重 → SQLite 持久排队 → 四个输入工人按 scope 串行处理 → 安全边界维护召回 → dsh 模型步骤 → 受 guard 保护的工具 → 持久交付账本 → 平台回执。

每域只有一个接入/发送责任方，更换 adapter 时在途输入/发送会阻止保存。普通 assistant 只在内部保留。发送同时经过 TS 角色 guard、Python 当前 generation/scope/静默校验与 operation 去重。中断输入标 uncertain、未决发送转 unknown，不自动重播或重发。

dsh 使用显式产品 profile 和插件清单，模型参数来自产品配置。不加载默认编码身份、shell、stock compaction、offload 或额外上传。原图保存在本地附件，最终请求内联原字节；请求正文先持久化，再交给 fetch。

## 记忆与会话

仓储写入、revision、幂等结果与 MemoryChanged outbox 在同一短事务提交。Recall 将变更、首次人物装载与距离刷新合成持久计划，dsh 在 runMaintenance/pre-step 边界应用并 flush，Python 再确认账本；首轮固定 system 先于记忆和聊天。

后台 jobs 在完整 turn 边界 fork 同配置分支，事件→人物→知识分阶段读写；主会话继续服务。阈值轮换还包含总结，校验完整尾部、最新依赖、原图与工具配对后，通过 epoch/generation/session CAS 切换。人格/Prompt 按首次使用冻结。细节见 [记忆机制](memory.md)。

SQLite 保存业务与恢复索引；dsh 日志是原生会话真相源；requests 目录保存每次最终 HTTP body 的精确压缩副本。观察索引不驱动执行。读历史不恢复 agent；事务不跨网络。数据库与目录关系见 [schema](sqlite_schema.md)，统计和隐私见 [请求观察](observability.md)。

薄桥握手接收传播策略快照；启停/静默更新推送新快照。失联或无授权快照不消费隐私入口，普通观察不阻断宿主插件链，回调不等待模型或网络确认。

## 正式代码的职责边界


Application仍拥有state/scope锁、工人、异步事件循环和dsh进程。模块提取不改变资源释放顺序，也不让子模块自行重启agent。Jobs保持提取阶段权限、CAS及claim/模板冻结的同一事务。网络请求在SQLite事务外；发送超时后只记录unknown，重复operation读取回执，不再次发群。

请求观察分为三条职责：`request_artifacts.py`限量读取压缩body并校验SHA256；`request_evidence.py`接受绑定会话的写入/事件同步，按UTF16 offset幂等追加输出；`request_query.py`先核对bot/scope/session归属，再在只读事务内计算分页、事件归属与变更指纹。后者不恢复任务、不创建agent、不调用模型；公开入口仍由request_evidence导出，既有HTTP/CLI调用不变。`request_stats.py`继续负责统计口径。

资产导入的`asset_validation.py`只校验包的全部分区及字段白名单，包括未勾选分区；`asset_preview.py`在调用方事务下读取版本、生成差异和CAS令牌；`assets.py`持有Application的state/config锁并提交组合修改。数据库先提交配置切换意图，事务外完成文件落盘；恢复沿用相同operation/fingerprint，不重复新增人格或Prompt版本。

TS的`product-driver.ts`拥有agent句柄、每scope执行链、在途RPC、取消和退出结算。`driver-observation.ts`只借用这些句柄，装配模型wire证据及事件/容量同步，自己只拥有观察游标。它不会创建/恢复/释放agent；原图恢复后的同一JSON仍由既有wireStream/evidence持久化。

后台的`request-ui.js`管理会话切换、generation、轮询、取消和翻页；`request-card.js`管理每张卡片的懒加载详情与局部revision；`request-render.js`只根据传入的实际请求body呈现文本、参数和原图。详情读取实时query/generation，过期响应不能覆盖新会话。展开节点仍跨轮询复用，完整输出可更新而不重读原图body。

新增TS模块须进入product-lock和wheel资源；静态JS须进入server的STATIC白名单及打包资源。快速合同测试会检查锁资源和JS import的实际可服务性，不能仅凭源码导入成功认定解包可运行。

## v4.0.2 图片与附加工具

media-lifecycle.ts在宿主维护边界管理版本化journal、每位置ID、描述覆盖、image工具结果与surface替换。Python拥有scope/epoch授权与已提交轮换后的media_cleanup账本，Node只删除自己登记的无有效引用附件。十工具固定全量schema；read_image/draw_cards仅主会话，三个写工具仅对应提取阶段。cards.py启动校验固定用户decks.json（不存在时加载包内默认目录），以系统随机源抽取配置中的牌堆并在SQLite事务内保存operation结果。记忆搜索和自动召回共享recall.retrieve，不引入向量库。


## v4.0.3 人格演化

jobs保存摘要与演化输入快照；evolution事务控制单次OCC提交与终态屏障；rotation仅在终态后冻结候选人格。生产dsh evolve在原提取分支只运行一次模型步骤，通过原生pre-step终止后续请求。
