# dsh 产品运行时

- 生产仅用 product profile/driver/plugins 与 product-tools.json；不得导入 tests、P0 Mock 或 probe。
- tests/support/p0 中的 p0.ts、personaweaver.ts、driver.ts 和 launcher 是隔离对照，保留有效回归，禁止生产装配。
- 固定父子工具 schema/排序，以 guard 和 Python 二次校验控制权限，不使用 restrict。
- 生产提示只来自产品配置；关闭 Harness identity/runtime context，不装配 stock bundle。
- 采用 runMaintenance 空闲屏障、空 user replacement、flush 与 operation ID 恢复；生产不得新增 agent/request。
- 空 user 仍留在 deriveMessages，当前 Responses wire 过滤它；不推广其他路由。
- 默认内联原图，不注册 inspect_image，不依赖 Files。
- 上游只读，setup-production.mjs 校验锁定 Node/commit/制品及 product-lock.json。
- 新增生产文件后同步产品锁摘要；不得改变主 session 的 prompt.test.ts/wire.test.ts。
- P2 首轮记忆由 pre-step 同批接纳，禁止在 system 首节点前直接 append；后续退场在 runMaintenance 中执行。
- P3通过jobs持久协调器与生产driver运行提取，固定七工具schema和双端阶段guard。旧工具定义（包括同名但参数变化）epoch须显式人工重置后升级；P4增加budget/summary/rotation-tail，冻结数据库人格版本；不启用stock compaction或改旧主历史。
