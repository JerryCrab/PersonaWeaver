# 项目文档

这里仅维护当前产品的运行、配置和系统合同。开发验证方法见 [开发与测试](../CONTRIBUTING.md)，阶段计划、验收和历史联调记录仅保留在本地，不随源码发布。

| 阅读目的 | 文档 |
|---|---|
| 安装依赖、启动、接入平台、备份与升级 | [运行与维护](operations.md) |
| 配置来源、凭据、作用域、人格和生效时机 | [配置说明](configuration.md) |
| 主机时区、中文提示覆盖和已有安装采用步骤 | [时间与中文提示](time_and_prompt_language.md) |
| 全部配置字段、默认值、范围和 Prompt 键 | [参数与模板](parameters_prompts.md) |
| token、图片、请求体和执行期限 | [容量与超时](capacity_timeouts.md) |
| 进程职责、数据流、模块与恢复边界 | [系统架构](system_architecture.md) |
| 表结构、版本、事务与迁移 | [SQLite schema](sqlite_schema.md) |
| 召回、退场、提取、总结和轮换 | [记忆机制](memory.md) |
| 后台页面、操作和只读历史 | [Web 管理台](web_admin.md) |
| 精确请求证据、usage、缓存与日志 | [请求观察与日志](observability.md) |
| 自定义普通牌堆、启动校验、覆盖与许可 | [静态牌堆配置](card_decks.md) |
| 模型工具参数、写入与发送约束 | [工具合同](tool_contracts.md) |
| 认证、发送权限和隐私边界 | [权限与隐私](commands_permissions.md) |

当前产品版本 4.0.3，配置版本 4，数据库 schema 12，epoch 上下文格式 5，记忆投影版本 2。这些是不同的版本维度；同一 schema 不代表旧 epoch 可以直接继续执行。升级前阅读运行指南。

- [v4.0.3 人格演化、版本历史与管理员回退](persona_evolution.md)
