# 开发验证：默认 fast，显式 full

普通开发、版本更新、打包、独立验收和本地 commit 默认运行 fast，并补充受影响专项。**full 仅在准备 push 远端之前，或用户明确要求时运行**；不得因版本更新、发布门槛或开发完成自行启动 full。不自动提交或推送。

## 环境与入口

从项目根目录复用现有 Python 环境、锁定 Node 和已经构建的 dsh 依赖：

```sh
.venv/bin/python scripts/test.py          # 默认 fast
.venv/bin/python scripts/test.py full     # 仅 push 远端前或用户明确要求时：完整回归和制品 E2E
```

入口设置 PYTHONPATH，优先使用项目旁 `.tools/node-v24.22.3-linux-x64/bin`，并为本机开发提供默认 DSH_SOURCE。直接运行专项时显式设置 `PYTHONPATH=..` 和 `DSH_SOURCE=/path/to/pinned-built-dsh`。生产安装仍要求显式 DSH_SOURCE，不猜测开发目录。

测试入口不安装依赖、不创建虚拟环境、不读取真实部署配置，不接真实模型或QQ。集成测试需要允许本机 HTTP/WS 和 asyncio socket；禁止本机 socket 的沙箱可能导致初始化/关闭失败。故障注入产生的 WARNING 不是失败，最终以测试结果与退出码为准。

## 测试层

| 层 | 内容 |
| --- | --- |
| fast | 显式白名单中的纯逻辑、真实SQLite、权限/CAS、配置、资产、请求统计、原生history、HTTP认证、Python合同；纯TS、类型和diff检查 |
| full | 全部产品Python、P0 Python合同、全部TS、十组浏览器、重新打包、三个zip完整性与独立启动检查、NapCat/OlivOS两条解包HTTP/WS E2E、类型和diff检查 |
| 受影响专项 | 被改动功能对应的慢集成或浏览器，不因它不属于fast而省略 |

fast在DshManager构造处设置失败哨兵，防止新增慢测试悄悄进入默认层。需要真实dsh的 ManagedRuntime 保留在full。`agent_runtime` 的 `npm test` 只运行纯TS；`npm run test:full` 运行全部TS，仍不等于仓库完整full。

full预计15–25分钟，随机器和测试变化。各阶段失败立即返回非零，不删断言或跳过重要测试来获得成功；修复后记录失败原因、专项复验及最终完整结果。最新结果见开发日志，不能以旧轮次数字证明当前代码。

## 专项示例与范围

```sh
export PYTHONPATH=..
export DSH_SOURCE=/path/to/pinned-built-dsh
.venv/bin/python -m unittest DeepSeekRP.tests.v4.test_v401_wire -v
.venv/bin/python -m unittest DeepSeekRP.tests.v4.test_t21_chat -v
.venv/bin/python -m DeepSeekRP.tests.v4.browser_v401
.venv/bin/python -m DeepSeekRP.tests.v4.browser_history
```

v4.0.1快速层覆盖资产白名单/全部分区校验、CAS与恢复、图片估算、usage完整性及加权缓存分母、UTF16幂等输出和生产资源闭包。wire专项核对实际HTTP正文与保存制品、原图字节、Unicode、落盘失败前禁止发送；聊天专项核对平台归一化后的单次正文、片段顺序、引用和内部source。

浏览器使用已有Playwright/Chromium、临时目录和合成本机服务。没有Browser插件时使用现有Playwright。十组入口为manual、t6、p2、p3、notifications、p5、overview、limits、history、v401。history检查自动会话/作用域切换、独立双分页、图片、竞态、重试、空态及只读性；v401检查资产、精确请求体、展开输出增量、阅读位置及零观察模型调用。

P0 Mock支持仅在 `agent_runtime/tests/support/p0`，必要合成证据在 `agent_runtime/tests/fixtures/p0`。生产运行不导入这些目录。源码整理不得删除必要测试或把生产启动建立在Mock上。

## 产物与提交前清理

用户的 `data/` 整体保留，不作为自动测试输出目录。测试状态和截图使用临时目录；日志推荐放 `/tmp`，可设置 `PYTHONDONTWRITEBYTECODE=1` 防止生成源码缓存。

full默认在 `dist/` 重新生成zip并完成解包验证；测试结束后可将本次制品移到 `/tmp` 归档，保持工作树不含构建产物。`scripts/package.py --out /tmp/目标目录` 支持独立受控构建。`check_artifacts.py` 可用 `PW_ARTIFACT_DIR` 指定制品目录，`package_e2e` 同样支持 `PW_ARTIFACT_DIR`，默认读取 dist；解包检查与 E2E 均优先使用显式 `DSH_SOURCE`。

提交前检查新源码、测试和文档均在Git候选清单；缓存、运行数据、密钥、虚拟环境、依赖链接及构建产物不入库。保留当前开发必需的 `.venv` 与 `agent_runtime/node_modules`，不要把所有未跟踪文件视为垃圾。`git diff --check` 通过不代表已经提交，也不代表真实平台质量验收。

## 本地工具与探针

专项测试通过 `PW_TEST_NODE` 指定 Node（默认从 PATH 查找 node），浏览器通过 `PW_TEST_CHROMIUM` 指定可执行文件；不设置时采用 Playwright 安装的 Chromium。直接运行专项须自行设置 PATH、DSH_SOURCE。回归 fixture 已去除原部署地址与主目录，只用于合成语义断言。

`agent_runtime/scripts/provider_probe.py`、`semantic_control.py`、`dsh_probe.ts` 是手动在线探针，不属于自动回归。显式设置 `PW_MODEL_KEY` 与 `PW_PROBE_BASE_URL` 后才可运行，可能产生模型费用；不再读取私人凭据文件。Python 探针参数见 --help，dsh_probe.ts 的位置参数为输出文件。输出放仓库外，公开前重新脱敏。

阶段开发记录不随源码发布。不得将历史日志或用户数据加入 Git 来补齐文档引用。
