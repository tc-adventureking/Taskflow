# Project Status

## 当前阶段
TaskFlow **1.1.0** 正式发布版本：支持 Codex CLI 独立并行会话 Worker、多模型 API Agentic Loop 并行 Worker、双宿主一致的模型/强度/自定义头像展示、蓝色主操作与可爱云狐图标，以及两轮红队 P0 清零安全隔离加固。

## 已完成
- [x] Phase 1：本机 Codex CLI 真并行 Worker（`worker_discovery.py`、`attempt_sandbox.py`、`codex_worker.py`），独立 `CODEX_HOME` 零 MCP/零插件/零云端 apps 隔离、Windows Job Object 进程树强杀、传递上游产物覆盖与实时模型/强度/PID 观测。
- [x] Phase 2：多模型 API Agentic Loop 并行 Worker（`agent_worker.py`），沙箱 5 工具受限执行、白名单写权、逐轮预算硬刹车、多轮上下文压缩与非阻塞 HTTP 实时取消。
- [x] Phase 3：双宿主（Codex / DSH）与离线包环境变量全量对齐、蓝色主按钮恢复、可爱云狐插件图标与模型家族头像展示。
- [x] 全量验证：103 项 Python 测试 + 6 组 Node/Chrome 回归全绿；真实 Codex 3 节点并行、真实 DSH + 4 路跨 Harness 混排并行、Codex+DSH 双宿主共享 WAL 账本 4 进程并发与跨进程 `hold` 实测全通过。

## 后续计划
- 发布 `v1.1.0` 后推进第二批 4 项 P1 + 2 项 P2 深度加固修复（`v1.1.1`）。
