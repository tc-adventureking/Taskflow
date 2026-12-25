# Project Status

## 当前阶段
TaskFlow v1.1 Phase 3 已通过指定回归，待最终审查。

## 已完成
- [x] 看板区分 Codex 独立会话和多轮 API 代理，展示实时耗时、用量与沙箱回收和拦截信息。仅有总 Token 时不推算分项。
- [x] 三处部署变量已同步。npm dry-run 清单包含四个 Worker 模块和看板，Windows 离线 ZIP 中各模块及两份看板已与源文件比对。
- [x] 6 组 Python 共 98 项及 6 组 Node 测试通过。Chrome 明暗主题下卡片保持 212×128，含费用时高 147px，无横向溢出或页面异常。原 appearance27.mjs 未改动。

## 进行中
无。

## 剩余目标
- [ ] 最终审查与版本发布。

## 下一步
- 审查未提交改动，发布前核对版本号。当前离线包仍为 1.0.0-rc.29。

## 阻塞 / 风险
- 本机运行 appearance27.mjs 需给 Chrome 启动参数增加 --force-device-scale-factor=2，与 Playwright 的设备缩放一致，否则 1250px 宿主内的 iframe 仅读到 625px。本次通过 work/tmp/dpi.cjs 临时加载该参数。
- 本阶段使用模拟 Worker 与宿主夹具，未调用真实模型。此前偶发的 Codex 超时退出检查失败本轮未复现。
