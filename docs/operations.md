# 运行与维护

PersonaWeaver 是独立 Python 本体加受管 Node/dsh 进程。NapCat 直接连接本体；OlivOS 通过薄桥连接，仍需单独启动本体。数据目录独立保存配置、SQLite、会话日志、附件和请求证据。

## 支持环境与依赖

本体当前采用 POSIX 文件锁（`fcntl`）与符号链接；本地已验证环境为 Linux。原生 Windows 不支持直接运行本体，请在 WSL 2 的 Linux 文件系统中安装完整环境。macOS 具备所需 POSIX 接口，但尚未做本项目安装验收。OlivOS 宿主本身的操作系统支持与独立本体不同；下面的流程以本体和平台在同一 Linux 环境为前提，跨主机/跨 WSL 网络部署不在此流程内。

| 依赖 | 要求 |
|---|---|
| Python | 3.11+，具备 venv 和 pip |
| Git | 2.26+，用于取得和核对锁定 dsh checkout |
| Node.js | 严格 24.22.3；即使上游接受其他版本，本产品校验仍拒绝 |
| pnpm | 11.28.5，与锁定上游的 packageManager 一致 |
| Python 包 | `requirements.txt`（websockets==16.1.1） |
| dsh | 提交 `841f76d3c51966375ebed9b25512ebce4ac02079`，版本 0.2.3-alpha.3，须安装依赖并完成构建 |

新电脑准备依赖需要访问 Git 和包仓库；实际聊天还需要模型端点及已登录的平台。启动暂停状态的管理台不需要模型 key。不要把旧电脑的虚拟环境或 node_modules 直接复制到另一操作系统。

## 新电脑首次安装

以下使用 Bash。先通过系统或版本管理工具安装上述 Python、Git、Node，并确认 `python3 --version`、`node --version`。若系统没有 venv/pip，先安装发行版对应组件。所有路径由你选择；示例只使用当前用户 HOME，不依赖开发者目录。

### 1. 放置项目与虚拟环境

```bash
export PW_INSTALL_ROOT="$HOME/personaweaver"
mkdir -p "$PW_INSTALL_ROOT"
cd "$PW_INSTALL_ROOT"
# 将开源仓库克隆为 DeepSeekRP；将下一行地址替换成实际发布地址。
git clone <PersonaWeaver仓库URL> DeepSeekRP
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r DeepSeekRP/requirements.txt
```

也可将 `personaweaver-core.zip` 解压到该目录，得到同样的 `DeepSeekRP/`，然后执行 venv 与 pip 命令。目录名及大小写须保持 DeepSeekRP，以便 `python -m DeepSeekRP.personaweaver` 从父目录导入。

制品分为 core、agent、olivos 三包。core 已含匹配 agent 接线；agent 包不是独立聊天服务；olivos 包只有宿主薄桥，不能代替本体。各包 `manifest.json` 包含版本和逐文件 SHA256。不要混用不同版本的本体与 agent。

### 2. 准备锁定 dsh

```bash
cd "$PW_INSTALL_ROOT"
npm install --global pnpm@11.28.5
pnpm --version  # 应为 11.28.5
node --version # 应为 v24.22.3
git clone https://github.com/deepseek-ai/deepseek-harness.git deepseek-harness
cd deepseek-harness
git checkout --detach 841f76d3c51966375ebed9b25512ebce4ac02079
pnpm install --frozen-lockfile
pnpm run build
cd "$PW_INSTALL_ROOT"
export DSH_SOURCE="$PW_INSTALL_ROOT/deepseek-harness"
node DeepSeekRP/agent_runtime/scripts/setup-production.mjs
```

若 Node 由系统目录提供、全局安装 pnpm 没有写权限，可使用用户级 Node 管理器，或现有 Corepack 提供该精确 pnpm 版本。构建方法对应锁定 checkout 的 README 与开发指南，不使用浮动 npx dsh 替代。

成功时 setup 输出 `Pinned runtime links ready`。它核对上游 commit、Node 版本、`runtime-lock.json` 中的构建文件 hash，以及 `product-lock.json` 中的产品资源，然后在产品 node_modules 建立本地链接。setup 不下载或构建上游。新机器完整联网安装尚未逐系统验证；若同提交重建仍出现 hash 差异，应保留错误文件名并核对工具链/构建，不删除校验或自行重写锁来绕过。

### 3. 初始化并启动

仍在 `$PW_INSTALL_ROOT` 且已激活虚拟环境：

```bash
export PW_STATE_DIR="$PW_INSTALL_ROOT/state"
python -m DeepSeekRP.personaweaver --data-dir "$PW_STATE_DIR" init
python -m DeepSeekRP.personaweaver --data-dir "$PW_STATE_DIR" admin admin YOUR_MASTER_ACCOUNT
python -m DeepSeekRP.personaweaver --data-dir "$PW_STATE_DIR" serve
```

将 `YOUR_MASTER_ACCOUNT` 替换为你要授权的主控账号标识；第一个 `admin` 是子命令，第二个是登录用户名。命令交互读取至少 12 字符密码，并将主控标识加入权限名单。浏览器访问 `http://127.0.0.1:8765`，用该用户名和密码登录。初始化默认关闭全局接纳和平台连接，没有启用作用域。

后台页面可访问且能登录，表示本体/Web 启动成功；它不证明模型和 QQ 已连接。完成下一节配置、检查平台状态后再启用接纳。终端 Ctrl+C 正常停机。

## 本地已有安装与再次启动

去除个人信息不会修改已有数据或让 key 自动失效。保留当前数据目录和配置，沿用已安装依赖，仅在启动环境中明确提供位置；从项目父目录运行，不要误用 init、迁移或 upgrade 命令替代正常启动。

```bash
cd /path/to/project-parent
source /path/to/python-venv/bin/activate
export PATH="/path/to/node-v24.22.3/bin:$PATH"
export DSH_SOURCE=/path/to/pinned-built-deepseek-harness
export PW_STATE_DIR=/path/to/existing-state
node DeepSeekRP/agent_runtime/scripts/setup-production.mjs
read -rs -p '模型 key: ' PW_MODEL_KEY
printf '\n'
export PW_MODEL_KEY
python -m DeepSeekRP.personaweaver --data-dir "$PW_STATE_DIR" serve
```

新终端需要重新激活环境并设置变量，也可由进程管理器注入。程序不自动读取 `.env`；`.env.example` 是变量名说明。若旧配置显式指定其他 `model.api_key_env`，它不会自动改名或回退，按 [配置说明](configuration.md#模型凭据名称统一) 使用显式切换流程。平台 token 同样通过本体环境提供，不能只设置模型 key 就期待平台鉴权成功。

重新移动项目或 dsh 目录后须重建依赖链接；setup 的 `stale dependency link` 表示旧 node_modules 仍指向旧位置。在停机并确认目标是本项目生成的 `agent_runtime/node_modules` 后，移走该链接目录并重跑 setup。不要移动或清理运行 data 来解决链接问题。

## 启动排查

| 现象 | 检查方式 |
|---|---|
| `No module named DeepSeekRP` | 当前目录须为 DeepSeekRP 的父目录，核对大小写和已激活的 Python |
| `No module named websockets` | 用运行服务的同一个 Python 执行 `python -m pip install -r DeepSeekRP/requirements.txt` |
| `No module named fcntl` | 说明在原生 Windows；改用 WSL Linux 环境 |
| `Node version mismatch` / 找不到 node | 核对 `node --version` 与 PATH，CLI 也支持在子命令前指定 `--node /path/to/node` |
| 缺少 DSH_SOURCE / commit mismatch | 设置已 checkout 到指定 commit 的上游目录，不指向 npm 包或产品 agent_runtime |
| artifact mismatch / 缺少 lib 文件 | 确认锁定 pnpm 已安装依赖并构建；不要跳过 hash 校验 |
| 后台端口被占用 | 检查是否已有本体在运行；暂停/停机后调整 config.json 的 web.port，或在管理台保存后重启 |
| writer.lock 获取失败 | 同一数据目录已有本体进程，先确认进程状态，不通过删除锁文件绕过 |
| 缺少模型 key / 模型检查失败 | 核对 config 指定的变量名、启动进程环境、Responses 路由和模型 ID |

完整模型/平台就绪仍须真实端点和回执验证；本机合成测试只能验证产品传输与生命周期合同。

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

数据库 schema 12 与 epoch 格式是不同合同。当前格式 5；旧格式或缺少准入标记不能继续模型执行。先在集中 Prompt 或资产预览中明确采用当前 `context_protocol`，保留自定义要求；默认模板不会覆盖已保存版本。

旧运行状态的显式清理入口须停机执行。先预览，再以新的外部备份路径执行：

```sh
python -m DeepSeekRP.personaweaver --data-dir /path/to/state upgrade-v401
python -m DeepSeekRP.personaweaver --data-dir /path/to/state upgrade-v401 --apply-backup /path/to/new-preupgrade-backup
```

执行先备份整个目录，再按 `upgrade_v401.py::RUNTIME` 清理输入/观察附件元数据、任务与阶段、发送和回执、装载与退场、总结轮换、epoch 首部与 Prompt 绑定、请求观察索引和登录会话；删除 `dsh/`、`requests/`。保留记忆及索引、人格/Prompt及其版本、配置、scope目录、账号与审计；全局和两平台关闭，scope禁用静默，新建epoch。旧 unknown 不能重放。存在 prepared 配置切换时必须先完成它。

这里的升级备份是原始整目录副本，不是 `snapshot` 格式；回退需停机并使用匹配旧代码，将整套备份恢复到独立目录。不要直接交给要求 `snapshot-manifest.json` 的 restore 命令。

同格式的代码整理或普通人格编辑不要求此清理。日常手动重置使用后台上下文入口，保留旧历史和记忆；这与跨格式清理不同。`verify-requests` 可只读校验请求证据，输出计数而非正文。

## v4.0.2 升级与回滚

先停止服务，备份完整运行目录与原版本代码/制品。安装新版本后schema12保留基础版本，新增v402_feature_version=1、写尝试/抽牌/缓存回收账本并将人物容量trigger更新为100；保留已有记忆、配置和人格。media新增describe_threshold=3、cache_bytes=268435456，不覆盖已配置字段。context合同升为4、工具合同升为2，旧epoch被阻止接续；保持暂停，审查旧/自定义Prompt提示，在管理台明确重置受影响域建立新epoch后再接纳。不要删除整个data目录或手动篡改旧历史。开发测试不执行用户实例升级。

回滚必须停止服务并恢复升级前完整运行目录与匹配旧版本；不要用旧代码直接连接已允许100条人物current的新库。退场flush失败时，暂停空闲后总览的“重试图片退场”仅恢复维护意图，不生成描述/群发；缺失描述或错误尾轮保留原图并显示阻塞，应核查后决定显式重置，不能当成已完成。缓存回收失败可用“重试退役图片回收”，重启也会补偿。

### 静态牌堆与许可

牌堆不是运行时可写参数：停机编辑`<data-dir>/decks.json`、重启校验加载，用户文件整体替代包内默认且升级不覆盖。完整JSON示例、schema v1及错误见[静态牌堆配置](card_decks.md)。升级前备份该文件；管理台资产包不包含它。项目许可证为GPL-3.0-only，安装包附顶层LICENSE；依赖许可分别保留。


## v4.0.3 人格演化

上下文格式5/十工具不能续接旧epoch。停机完整备份、使用既有显式升级预览/重置流程后再启用新会话；仅代码启动加法迁移不会改旧人格文字或epoch。全目录备份保留所有人格历史及演化审计，详见 [升级与恢复](persona_evolution.md#存储迁移导出和升级)。

## 主机时间与中文说明

默认 Prompt、工具及嵌套参数说明以中文叙述，机器标识保持原值。新模型消息及管理台可读时间按服务端主机时区显示，不按浏览器时区；存储与审计原文不重写。已有自定义模板不自动覆盖，旧工具合同须暂停空闲后显式重置上下文。详细边界与采用步骤见[时间与中文提示](time_and_prompt_language.md)。
