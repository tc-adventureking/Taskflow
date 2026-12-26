# Project Status

## 当前阶段
main 已启用强制 Windows CI。

## 已完成
- [x] TaskFlow 1.1.5 已发布到 GitHub 和 npm，包含会话工作区、共享分层布局和拖动修复。
- [x] 主分支使用 PR 合并，禁止删除和强推，允许个人维护者自行合并。
- [x] Windows CI 在每个发往 main 的 PR 上验证 Python 引擎、前端构建、面板一致性、浏览器交互及 DSH 打包。
- [x] PR 必须跟上最新 main，并通过由 GitHub Actions 运行的 TaskFlow Windows CI。
- [x] 已在 GitHub Windows 运行机验证 64 项 Python 测试、12 组 Node 与浏览器测试、画布重建一致性和 DSH 打包。

## 进行中
无

## 剩余目标
无

## 下一步
- 维护者更新 PR 后，等待必需检查通过再合并。

## 阻塞 / 风险
- 如果旧 PR 缺少必需检查，请更新分支以触发工作流。
