# Project Status

## 当前阶段
TaskFlow v1.1（`feat/v1.1-parallel-workers`）全部 3 个阶段、两轮红队 P0/P1 安全清零修复及真实 Codex 端到端并行交互验收已完成。

## 已完成
- [x] Phase 1：本机 Codex CLI 真并行 Worker（`worker_discovery.py`、`attempt_sandbox.py`、`codex_worker.py`），Windows Job Object 进程树强杀、传递上游产物覆盖、实时观测 `observedModel`/`observedEffort`/`workerPid`/`workerBirth`。
- [x] Phase 2：多模型 API Agentic Loop 并行 Worker（`agent_worker.py`），沙箱 5 工具受限执行、白名单写权、逐轮预算硬刹车、多轮上下文压缩与非阻塞 HTTP 实时取消。
- [x] Phase 3：统一显示真实模型型号、推理强度与对应龙/鲸鱼模型头像（双宿主一致、卡片保持 `212×128` / `147px`），同步 `.mcp.json`、`windows/install.py` 与 `windows/pack/dsh/index.js`。
- [x] 两轮红队安全清零（#1–#9）：子 Codex 独立隔离 `CODEX_HOME`（实测 `mcp_tools: []` 零本地 MCP、零云端 apps、零插件、不污染全局 `config.toml`）、沙箱正文凭据扫描 + 文件数/体积硬上限、外部 API 快照后缀白名单与降级拒绝、DSH 活跃运行会话免受 LRU 误杀、`guard_tests` 锁定观察者 `maxTurns`/`timeoutSeconds`。
- [x] 103 项 Python 测试 + 6 组 Node/Chrome 回归全绿，真实 Codex + Chrome 3 节点并行实战与交付代码执行全部通过。

## 下一步
- 按需继续 DSH 端真实交互截图测试，或合入 `main` 发布 `v1.1.0`。
