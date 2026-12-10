# PersonaWeaver 开发指南

- 独立 Python 本体在 personaweaver/；Node/dsh 生产接线在 agent_runtime/，NapCat 与 OlivOS adapter 在 adapters/。
- Python 管理 SQLite、权限、输入/交付账本；dsh 管理原生模型会话。事务不跨网络，operation 幂等，unknown 不自动重发。
- 固定十工具及双端角色/阶段 guard。普通 assistant 不外发；提取子会话不能发群，主会话不能直接写记忆。
- 人格与 Prompt 按 epoch/任务首次使用冻结；旧合同不能隐式接续。维护退场使用 runMaintenance、空 user replacement 和 flush。
- 修改功能同步 docs；新增生产 TS/静态资源同步锁摘要、分发资源与服务白名单。
- 凭据只读环境变量。日志不输出正文、私密路径或密钥；回归数据必须合成或脱敏。
- data/ 是用户运行数据，未经明确要求不得整理、迁移、重置或删除。开发日志仅本地保留，不纳入 Git。
- 默认运行 fast 并补受影响专项；full 仅在准备 push 远端之前或用户明确要求时运行。版本更新、打包、开发完成、独立验收和本地 commit 均不自动触发 full。方法见 CONTRIBUTING.md。
- 保留必要测试，不为通过测试放宽权限/一致性断言。测试输出放临时目录，勿提交缓存、依赖或构建产物。
- commit/push、真实平台和付费模型操作依用户授权；普通开发不自动执行。
