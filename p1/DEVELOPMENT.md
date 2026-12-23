# Taskflow 首次交付前的开发与验收

项目经理由当前 Codex 主会话担任，负责规划、分工、集成和验收。独立节点负责调查、开发、批量测试和简短回报。需求缺口影响验收时直接在原对话澄清。交付目标明确后可以自主推进，无需增加用户确认。本文只覆盖首次正式交付前的工作。

## 已知冲突与经理验收

发现影响业务正确性的契约分歧时，经理先复现并查真实调用方，记录脱敏证据、影响和待保持的不变量。普通缺陷可直接修复。经理通过开工计划、提交或接管的 `concerns` 按需登记。单独补报不覆盖已提交文件，也不重启路由。冲突随运行保留，改派和临时模型仅收到问题与影响。需要额外上下文时经理自行选择提供必要资料。

登记后，合并候选即使通过内置检查也进入 `needs_validation`。经理依据实际调用、兼容边界与业务不变量核验每一项，使用当前修订和摘要提交 `decision.resolutions`。程序校验编号完整、候选一致和处置字段。兼容方案和授权依据的真实性由经理核实。未解决时可继续修复，或给出证据、方案、代价和可用范围，无法验证用 blocked，停止用 stop。新版本默认继承未完成运行中的冲突，无关项目可显式用 `newProject=true`。无冲突且未选额外验收时仍自动交付。

## 权限在哪里生效

| 场景 | 可用能力 |
| --- | --- |
| 主会话 | 按宿主的实际授权在隔离开发副本读写、复现、调试、执行命令、使用项目内依赖、官方文档、网络、MCP、Skills。可只读查看获准的相关版本历史和诊断。 |
| workspace 拓扑节点 | 独立临时工作区、上游文件、受限本地命令与自测。命令不继承整个宿主环境。无外网、无额外插件。 |
| source 节点与经理临时模型阶段 | 只使用提供的需求、契约、参考内容和诊断返回源码。需要额外能力时经理可以自己处理。 |
| 插件 | 调度、合并、校验和记录交付。没有代替宿主执行任意命令的入口。主会话自行使用已获授权的工具，额外权限按宿主流程处理。 |

原仓库、凭证、全局配置及真实部署环境保持不动。安装仅限宿主允许的项目局部或临时环境。隐藏测试、评分器与答案必须保存在开发者及节点均不可读取的独立环境，开发副本只接收已授权材料。外验在首次正式交付封存后单独执行。拷贝工具无法替代宿主文件隔离，也无法识别所有机密。

## 存量项目

已有安全开发副本时可以直接使用。经理按需读取文档、资产、构建清单、依赖锁文件、测试与脱敏样本。需要历史可在获准仓库查看相关 git log、git show 或脱敏导出，不复制 .git 内的配置和凭证。拓扑 inspect 的小文本容量只约束向节点传递的上下文。经理在宿主侧可处理完整项目，插件自有文件交接仍遵守其清单和容量限制。

也可用 taskflow_pm_context(development=true,brief=true) 返回的 hostHelper。用相对路径列出授权的 files 与 readOnly，后者只用于回归，不能由候选覆盖。原文件不动。以原迁移项目为例，清单见 [legacy-inputs.json](scalebench/legacy-inputs.json)。以下命令在项目根目录执行，目标和回执应为新路径。

```powershell
$helper = "p1/runtime/development.py"
python -I -B $helper stage p1/scalebench/legacy p1/scalebench/legacy-inputs.json work/dev-copy work/dev-copy.json
```

经理编辑开发副本后，提交计划内文件。需要验收时，以新建目录从授权原件叠加当前候选。将下列变量换成 MCP 回执的 candidate.folder、candidate.digest 及准备交付的包路径。若无包，省略 --artifact。目录外的摘要回执自行保管。

```powershell
python -I -B $helper stage p1/scalebench/legacy p1/scalebench/legacy-inputs.json work/dev-check work/dev-check.json --candidate $folder --digest $digest
# 在副本执行项目本身的命令，记录退出码。需要修改输入的构建另用副本。
python -I -B $helper verify work/dev-check work/dev-check.json --artifact $package
```

verify 复核输入文件字节，计算可选包的 SHA256。测试结果须单独核实。新增输出不自动纳入交付。无论使用哪套工具，都应核对最终给用户的文件或安装包，在需要时对实际产物做干净试装或模拟部署。

## 经理决策

- 可选 preflight 在 pm_start 或 pm_propose 的计划中写验收目标。未选择时沿用自动交付。tests=0 可单独使用 browser 或自定义宿主流程。页面验收优先用 preflight="iab: 实测目标"。当前经理使用宿主授权的可见内置浏览器。静态页通过 candidate.visibleBrowser.previewHelper 读取摘要匹配的指定资源副本，只在 127.0.0.1 上提供十分钟临时预览。请先审阅页面，禁止使用不可信脚本、外部地址、私人浏览器和凭证。使用相对资源路径。动态项目在隔离副本按项目方式启动本地服务。验收通过时 decision.iabObservation 记录操作和实际观察，运行时只验证记录、候选摘要和修订关联，不能独立证明宿主操作。工具不可用用 blocked。另选 browser 时保留 app.make_server 的无头 Edge 兼容回归。
- needs_fix 可按 revision 修改或路由。内置验收未通过时禁止直接放行。仅环境变化可用 recheck 并说明具体变化。修复次数由经理根据耗时、进度、预算和预期收益决定。维持原等待超时、路由预算控制及节点恢复策略。缺主会话计量时只把已知费用当作下限。
- needs_validation 时，经理在授权范围完成所选验收。通过后 pm_commit 传 run、version、revision 和 decision，包含 action=accept、digest、summary，可附 artifactSha256。经理回填的实测说明与包摘要由宿主负责，插件校验候选和修订关联，不独立执行宿主命令。需要修改可直接提交 files 或 route，之后重验。
- 无法继续用 stop。缺权限、依赖或工具时用 blocked 并列明未验证项。保留失败诊断和真实冲突，不修改原回归或以跳过充当通过。正式交付后按实际范围说明源码、包位置和验收结果。

## DSH 主会话

DSH 使用宿主 tools.register 和 session-scoped 右栏插槽，共用 mcp_app.dispatch 与 gateway。主会话由 exec.agent.session.id 提供，右栏使用插槽 sessionId 并核对当前显示会话。scope 使用独立命名空间，不从 Codex 日志推断 DSH 主会话计费。可选 preflight 以 dsh: 开头。审阅候选后 taskflow_preview 只接受当前摘要与指定静态资源。右栏调用 sidebarRight.openTab，requested 仅指发出打开请求。同一可见页操作通过时 decision.dshObservation 填 source、steps 和 result，来源为 host 或 user，不得用预览请求或无头回归充当交互证据。

## 验证

从项目根运行 `python -I -B -m unittest discover -s p1/tests`。本机 `p1/tests/check_development.py` 使用既有候选与原回归，要求有本地工作数据、MXC 和 Edge。它只复现原断言差异，并验证空目录试装，不调用隐藏评分器。设置进程变量 `TASKFLOW_DEVELOPMENT_CHECK=1` 后在 p1/desktop 执行 `node pm-check.mjs` 验证临时 MCP 宿主、候选、打包试运行与侧栏。历史 P15 的 trial.py 和 upgrade.py 仅用于已冻结实验，复核其运行时应使用配套证据存档。

## 集成与改图

快捷入口允许以 own=[] 启动带分支的任务。完整计划的经理节点也可填写 files=[]。两者均等待经理核验合并候选。workspace 的授权引用置于隔离工作区 inputs.json 末项的 referenceOnly 中，交接清单排除该文件。pm_context 的 inspect 默认只返回结构，读取正文须指定 read。正文和完整日志只应在定位问题时按需读取。

在集成阶段通过 pm_propose 提交同一运行的完整新图，沿用 seq、expected 和 base。追加 change 并变更节点，保留旧版约束和验收要求。新增节点须接入唯一末端。revision_queued 只表示已排队。核对 version 后再提交或验收。被替换的节点保留旧尝试，使用新的工作区复验。不可调整已封存或交付的运行。

budgetLive 以发起回合累计的经理用量、当次运行的独立节点尝试和经理路由阶段为口径。只有 plan.targetCredits 指定时才有目标、余额和超额状态。限制按已经上报的用量在下一次模型派工前判断，不能保证在途请求不超额。DSH 的原生用量单列，不推算为 Codex 积分。历史分桶保留任务种类、上下文规模、调用次数与实测 token，不记录正文。拆分建议依据历史质量和依赖时间。
