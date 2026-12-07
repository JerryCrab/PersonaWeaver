# PersonaWeaver

面向 QQ 群聊与私聊的独立 AI 运行服务，支持 NapCat 和 OlivOS 接入。Python 本体负责配置、记忆、权限与交付；受管 Node/dsh 负责模型会话与工具循环；本机 Web 管理台提供运行控制、人格和模板配置、记忆浏览与精确请求观察。

产品使用事件、人物画像和知识三类记忆，支持词法召回、版本退场、后台分支提取、总结及安全会话轮换。普通 assistant 输出不直接外发，只有经权限校验的发送工具可以产生平台消息；不确定交付不会自动重发。

从 [运行与维护](docs/operations.md) 开始安装和接入，完整导航见 [项目文档](docs/README.md)。当前版本 4.0.1，需要 Python 3.11+、锁定 Node 24.22.3 和匹配 dsh 构建。模型协议固定 Responses；实际端点须支持对应工具与图片合同。默认关闭平台和接纳，凭据通过 `PW_MODEL_KEY` 等环境变量提供。

开发与测试见 [CONTRIBUTING](CONTRIBUTING.md)；阶段开发记录仅保留在本地，不随源码发布。源码构建可用 `.venv/bin/python scripts/package.py --out /tmp/personaweaver-artifacts`。测试结果反映各自代码时点，本机合成回归不代表真实模型语义质量或 QQ 平台送达验证。
