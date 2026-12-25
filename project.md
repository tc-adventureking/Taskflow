# Project Status

## 当前阶段
TaskFlow `1.1.0` 已发布；`main` 合并了 v1.1 深度加固补丁（4 项 P1 + 2 项 P2 + `codex exec --json` JSONL 结构化事件流与 `threadId`/`turnId`/精确分项 `usage` 证据链），待用户确认后再决定下一版本发布时机。

## 已完成
- [x] `v1.1.0` 已合并发布至 GitHub Release 与 npm（OIDC 溯源校验通过）。
- [x] `codex_worker.py` 切换至 `codex exec --json` 实时管道 JSONL 解析，实时回写 `threadId`、`turnId`、`observedModel`、`observedEffort`、`workerPid`/`workerBirth`，并在 `usage` 中如实上报精确 `input`/`cached`/`output` 分项；节点详情「并行会话状态」展示 `会话线程` 与 `轮次标识`。
- [x] 完成全部 4 项 P1 + 2 项 P2 加固：独立 `stderr.log`、HTTP `connect` 竞态取消保护、崩溃后孤儿 `codex-home/auth.json` 清扫、仓库被锁无关文件跳过容错、DSH 按 `run.id` 维护活跃集合防误杀、`on_update` 遥测容错。
- [x] 108 项 Python 测试 + 6 组 Node/Chrome 回归 + 真实 `codex.exe exec --json`（0-MCP 隔离 + `threadId`/`turnId`/结构化 `usage`）全绿。

## 后续计划
- 等待用户指示是否基于当前 `main` 打包发布 `v1.1.1`。

## 1.1.1 待发布
- 修复 Worker 沙箱全量复制聊天目录和 Codex 临时目录非 Git 启动失败；按节点授权输入复制，保留沙箱权限和大小限制。
- Windows 回归及可复现无额度 CLI 探测：[verification-v1.1.1](docs/verification-v1.1.1.md)。发布前仍须结束旧任务；本次仅含代码变更，尚未发布。
