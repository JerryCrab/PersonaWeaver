# 运行与维护

PersonaWeaver 是独立 Python 本体加受管 Node/dsh 进程。NapCat 直接连接本体；OlivOS 通过薄桥连接，仍需单独启动本体。数据目录独立保存配置、SQLite、会话日志、附件和请求证据。

## 安装

需要 Python 3.11+、`requirements.txt` 中的依赖，以及严格匹配的 Node 24.22.3。dsh 使用提交 `841f76d3c51966375ebed9b25512ebce4ac02079`（0.2.3-alpha.3），其依赖与构建按锁定 checkout 准备。`agent_runtime/runtime-lock.json` 校验上游构建产物，`product-lock.json` 校验产品接线；仅版本名相同而 hash 不同也会拒绝启动。生产 setup 不下载依赖或修改上游，必须明确设置 `DSH_SOURCE`。

制品有三份：`personaweaver-core.zip` 包含 Python、后台资源、产品文档及匹配 agent；`personaweaver-agent.zip` 是同版本接线，不是独立聊天服务；`personaweaver-olivos.zip` 仅为宿主薄桥。本体 zip 解压后为 `DeepSeekRP/`。各包的 `manifest.json` 含版本和逐文件 SHA256。升级整体替换匹配的本体与 agent，不混用版本。构建方法见 [开发说明](../CONTRIBUTING.md)。

以下命令在 `DeepSeekRP/` 的父目录执行。先准备 Python 虚拟环境并激活；路径是部署者需替换的示例，不指向已有测试数据。

```bash
export PATH=/path/to/node-v24.22.3/bin:$PATH
export DSH_SOURCE=/path/to/pinned-built-deepseek-harness
python -m pip install -r DeepSeekRP/requirements.txt
node DeepSeekRP/agent_runtime/scripts/setup-production.mjs
python -m DeepSeekRP.personaweaver --data-dir /path/to/new-state init
python -m DeepSeekRP.personaweaver --data-dir /path/to/new-state admin admin YOUR_MASTER_ACCOUNT
export PW_MODEL_KEY  # 通过启动环境或秘密管理器提供值
python -m DeepSeekRP.personaweaver --data-dir /path/to/new-state serve
```

`admin` 交互读取至少 12 字符的密码，并将 `master_account` 纳入主控名单。默认后台为 `http://127.0.0.1:8765`。程序不自动读取 `.env`；`.env.example` 只是变量说明。也可安装 wheel，但仍需外部锁定 dsh；不要让源码与 wheel 同时占用同一 Python 导入路径。全局 CLI 还支持 `--node` 指定 Node 可执行文件。

## 首次配置与接入

初始化后全局接纳及平台连接关闭，没有启用作用域。在管理台按下列顺序配置：

1. 在连接与配置页确认模型的 `base_url`、`id`、`api_key_env`。当前协议固定 `openai-responses`，根地址追加 `/responses`；默认地址/型号不保证所选服务实际支持该路由。设置本体环境中的 `PW_MODEL_KEY`，然后显式执行模型连通检查。检查是可能计费的合成请求，不创建业务 session、不调用业务工具、不发平台消息。
2. 在总览设置当前机器人 ID、群或私聊作用域、每域唯一 adapter，以及启用/静默状态。私聊必须单独配置。总览批量保存须全局暂停且空闲；保存成功不代表平台已鉴权。
3. 设置平台连接并查看总览中的 online/bots。确认机器人身份匹配，再开启所需 scope 和全局接纳。静默/forbid 的优先级高于要求回复。

**NapCat：** 在已登录 NapCat 中启用 OneBot 11 正向 WebSocket，使用数组消息格式；将地址填入 `napcat.url`，双方使用相同访问令牌，本体从 `PW_NAPCAT_TOKEN` 读取。`napcat.bot_id` 同时是产品当前 bot 身份配置。平台安装、登录和启动独立于本体。

**OlivOS：** 将薄桥制品安装到已登录的宿主，宿主具备 `websockets` 依赖。本体 `bridge.enabled` 开启回环监听，默认端口 8766。从宿主进程环境提供 `PW_BRIDGE_URL`（默认 `ws://127.0.0.1:8766`）、与本体一致的 `PW_BRIDGE_TOKEN`、持久且独立的 `PW_BRIDGE_STATE` 交付去重目录。薄桥在事件到来时连接，不读取旧产品数据。宿主 reload/stop 关闭桥连接，不代替停止独立本体。

普通 assistant 输出只在内部保留，真正外发必须经发送工具。NapCat 平台确认和 OlivOS `host_accepted` 含义不同，后者不证明平台送达；`unknown` 不自动重发。排查时查看交付账本，而非把模型文字当作发送结果。

## 暂停、停机与日常修改

总览暂停停止接纳，不能等同于进程退出或撤销远端请求。等活动输入、提取、发送及维护结算后再维护。`serve` 接收 SIGINT/SIGTERM，等待资源关闭；不要在本体仍运行时复制单个 SQLite 文件作为完整备份。

预算/媒体/期限/传输参数要求暂停空闲后保存，管理台重建受管进程；Web 监听参数下次本体启动生效。已有会话的模型变更必须使用明确重置切换入口。人格和 Prompt 保存不改写已冻结首部或任务。详见 [配置说明](configuration.md)。

## 整目录备份与恢复

停机后执行，目标须为不存在的外部目录：

```sh
python -m DeepSeekRP.personaweaver --data-dir /path/to/state snapshot /path/to/new-backup
python -m DeepSeekRP.personaweaver --data-dir /path/to/new-restored-state restore /path/to/new-backup
```

snapshot 拒绝符号链接，校验文件 hash 并写入 `snapshot-manifest.json`。restore 校验所有文件以及核心代码、product-lock、runtime-lock 的组合，必须用制作快照时匹配的版本；它不覆盖现有目录。完整备份包含私密聊天、原图和请求正文，按运行数据管理。恢复后先核查配置开关与平台状态，再启动。只替换数据库或 config 不能构成整套回滚。

## 数据库迁移

schema 9/10/11 只能显式迁移到新目录；在线启动不升级旧库：

```sh
python -m DeepSeekRP.personaweaver --data-dir /path/to/new-state migrate /path/to/source.sqlite
```

源库以只读一致备份保留，目标为 schema 12；单库迁移不搬运配置、原图或 dsh 日志。核对 ID 冲突映射和迁移归档，明确创建新上下文，再启用域。详见 [schema 与迁移](sqlite_schema.md)。

隔离联调副本可使用 `migrate SOURCE --prepare-test --adapter olivos`（或 napcat）：清除副本登录账号/会话，从记忆归属建立禁用静默的 scope，不读取旧配置/人格文件；随后重新建管理员。`memory-check` 核对副本记忆可读性。不要把该入口用于在线运行目录。

## 上下文格式升级

数据库 schema 12 与 epoch 格式是不同合同。当前格式 3；旧格式 2 或缺少准入标记不能继续模型执行。先在集中 Prompt 或资产预览中明确采用当前 `context_protocol`，保留自定义要求；默认模板不会覆盖已保存版本。

旧运行状态的显式清理入口须停机执行。先预览，再以新的外部备份路径执行：

```sh
python -m DeepSeekRP.personaweaver --data-dir /path/to/state upgrade-v401
python -m DeepSeekRP.personaweaver --data-dir /path/to/state upgrade-v401 --apply-backup /path/to/new-preupgrade-backup
```

执行先备份整个目录，再按 `upgrade_v401.py::RUNTIME` 清理输入/观察附件元数据、任务与阶段、发送和回执、装载与退场、总结轮换、epoch 首部与 Prompt 绑定、请求观察索引和登录会话；删除 `dsh/`、`requests/`。保留记忆及索引、人格/Prompt及其版本、配置、scope目录、账号与审计；全局和两平台关闭，scope禁用静默，新建epoch。旧 unknown 不能重放。存在 prepared 配置切换时必须先完成它。

这里的升级备份是原始整目录副本，不是 `snapshot` 格式；回退需停机并使用匹配旧代码，将整套备份恢复到独立目录。不要直接交给要求 `snapshot-manifest.json` 的 restore 命令。

同格式的代码整理或普通人格编辑不要求此清理。日常手动重置使用后台上下文入口，保留旧历史和记忆；这与跨格式清理不同。`verify-requests` 可只读校验请求证据，输出计数而非正文。
