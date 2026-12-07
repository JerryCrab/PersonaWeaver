# 产品 dsh 运行时

Python `personaweaver/dsh.py` 管理 `scripts/product-driver.ts` 的独立子进程。正式装配只有 `profiles/product.ts` 和 `product-lock.json` 列出的插件/合同；不装配 stock bundle、Mock launcher 或旧命令入口。权限仍由 TS 阶段 guard 与 Python 服务端共同判断，普通 assistant 输出不发送。

安装前提供 Node 24.22.3 和已构建的锁定 dsh checkout，然后执行：

```sh
export DSH_SOURCE=/path/to/pinned-built-deepseek-harness
node agent_runtime/scripts/setup-production.mjs
```

安装器要求显式 DSH_SOURCE，先验证 Node、上游commit/制品hash及产品hash，再建立本地依赖链接；不修改上游、不安装浮动版本。依赖准备与制品采用见 [安装说明](../docs/operations.md)。`runtime-lock.json` 只锁上游，`product-lock.json` 只锁生产资源；新增生产模块须同步后者与Python包资源。

正式职责：product 提供工具/阶段约束，retirement 使用原生维护屏障和幂等操作，budget/limits 控制容量与请求bytes，summary/rotation-tail 支持总结和轮换，context-payload 显式投影记忆与聊天，original-image 在wire前恢复原图，request-evidence 保存同一最终body，history 只读持久事件。模型请求和只读history是不同入口，不因浏览触发agent。

开发默认从仓库根运行 `.venv/bin/python scripts/test.py`，本目录 `npm test` 仅运行纯TS。完整发布门槛必须显式授权，见 [测试分层](../CONTRIBUTING.md)。

P0 Mock profile、manager/service/bridge、旧合同和launcher已迁至 `tests/support/p0`，仅用于原型回归；不是可部署的第二套产品。6份必要的历史合成记录在 `tests/fixtures/p0`，其他阶段输出移出源码。`tests/prompt.test.ts` 与 `wire.test.ts` 只调整依赖路径，原有行为断言保留。产品仓库的显式 probe 脚本不进入分发、不自动执行；用户自己的 probe 和配置不在清理范围。

T23将driver的模型观察接线提取到`scripts/driver-observation.ts`，调度、agent所有权、取消/结算仍留在product-driver。观察只推进已成功持久化的游标，不接管生命周期。新增模块同步product-lock和wheel/zip资源，详见[职责边界](../docs/system_architecture.md#正式代码的职责边界)。
