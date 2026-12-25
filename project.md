# Project Status

## 当前阶段
TaskFlow 1.0.0-rc.29 预发布版包含全部 P0/P1 可靠性与安全修复、Codex/DSH 双端与离线包配置对齐，以及统一去 AI 味的工作台视觉与鼠标交互改版。

## 已完成
- [x] 修复 7 项 P0 与 7 项 P1 问题（DSH 离线缓存适配、`guard_tests` 生产节点放行、`workspace` 写节点接管、发送前撤销预算统计、`revise` 外部漂移检测与显式 `rebase`、Windows 复用 PID 容错、嵌入式核验探针原生 API 锁定与 DOCTYPE 保留、双端及离线 `TF_*` 透传与 510s 超时、工具版本变更容错、SQLite WAL + 只读事务分离、计划级测试前置校验与 `ConnectionRefused` 标记、DSH 宿主容错/进程上限/侧栏重试、缩放下限 0.1 与编辑器修复）。
- [x] 六份样式表统一明暗设计系统与鼠标按压/拖拽手感改版，并重新编译 `board.html`。
- [x] 71 个 Python 测试、4 个 Node 回归套件、324 组拓扑布局及真实 Chrome 双端外观与红队探针验证全部通过。

## 剩余目标
- [ ] 在真实 Windows 桌面 DSH 与 Codex 宿主中完成人工端到端交互验收。
