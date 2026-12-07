# v4 回归

`v4/` 覆盖迁移保真/清来源、scope/CAS/幂等、持久发送未知状态、认证/CSRF、旧控制路由失效、媒体顺序、宿主发送账本、WS回执和代次、真实 dsh + 本机 Provider/OneBot、冷恢复及隔离后台测试。

`v4/schema9.sql` 是旧 schema 的合成空库 DDL，用于离线迁移，不是在线兼容实现。`fixtures/v35_recall.json` 留作 P2 词法召回质量基线。旧 W1–W4/证据图/旧 Provider/命令合同测试随实现退役；不将减少测试数作为完成证明。

P0 有效合同/真实探针离线证据测试保留在 agent_runtime/tests；生产退场测试为 product.test.ts。测试不连接真实 QQ 或远端模型。
