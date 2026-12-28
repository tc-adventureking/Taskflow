# TaskFlow 任务拓扑

[English](README.en.md) · [Windows x64 发行包](https://github.com/tc-adventureking/Taskflow/releases/tag/v1.1.6) · [安全反馈](SECURITY.md)

**1.1.6**，面向 Windows 11 x64。当前会话负责拆分任务、比较方案、提交拓扑和检查交付。节点可以独立执行或等待上游，支持修订、重批、暂停和恢复。拓扑由需求决定。

**静默执行与交付**　每次 DSH 执行和计划审查使用独立的临时模型会话，不登记桌面聊天。点击节点阅读中间文件。最终审核汇合所有终点，运行计划的集成检查。合并时在项目根目录写入 `output.md`，优先使用节点明确交付的同名报告，否则自动汇总。建议先预览，已有报告将随合并替换，回滚会恢复原文件。

**会话工作区**　Codex 按会话保存项目目录。先用 `taskflow_pm_context` 查询。用户指定项目后，可用 `taskflow_bind_workspace` 传入 `root` 绝对路径，再核对侧栏目录。存在未结束任务时会返回 `workspace_busy`。切换项目不会移动文件，切回原目录可查看原有历史。DSH 桌面插件仍使用主会话的项目目录。

**任务画布**　Codex 和 DSH 共用离线 elkjs 分层布局和直角连线。如果已有 A → B → C，画布默认省略 A → C。点击“展开 … 条连线”可原位查看全部依赖。节点详情、编辑器和执行时的上游输入始终保留完整依赖。拖动节点调整位置，点击或按 Enter 查看详情。刷新进度或用量时保留手动位置，自动排布支持撤销。

**最终集成测试**　Codex 和 DSH 在所有节点完成后检查组合产物，交付前复跑。请提供计划级 `required` 和 `tests`，用 `read` 覆盖所有 `file:相对路径` 和无文件终点的节点 ID，或配置 `TF_TEST_ROOT` 中固定摘要的可信 unittest。示例将两个输出拼接后与预期比较。仅写“测试通过”或只提交节点检查不能交付。声明式断言不执行应用代码，需验证真实行为时请使用可信测试套件。

```json
{"required":["joint"],"tests":[{"id":"joint","checks":[{"expr":{"op":"concat","args":[{"op":"read","key":"file:a.txt"},{"op":"read","key":"file:b.txt"}]},"expected":"AB"}]}]}
```

**Codex 自动审批**　已授权沙箱模型计划在后端按规则审批，仍须显式设置 `authorizeModels=true`。手动确认传 `confirm=true`。工作区授权、操作系统权限和最终交付不由此代批。

**DSH 自动审查**　提交计划后，当前会话自动展示拓扑。简单的本地常量节点走规则审查，其他计划会交给独立的只读审查会话，可能产生模型费用。审查模型会收到计划内容，请勿在计划中填写密钥。可通过 TF_REVIEW_MODEL 指定 DSH 已发现的 provider/model。若需手动确认，请明确要求传入 confirm=true。首次计划审查被拒或连续两次无有效回复时，未启动的任务转入只读重新规划。修订受阻时，主会话收到原因和可继续的节点。该流程不代批系统权限。

![模拟任务的依赖、验收结果与交付文件](https://raw.githubusercontent.com/tc-adventureking/Taskflow/v1.1.6/docs/graph-v1.png)

上图用模拟数据演示，未调用真实模型。选用下列一种安装方式。请先结束旧任务并停用同一宿主里的旧插件。1.x 不读取 0.x 的运行账本，原版见 [0.21.0-beta.2](https://github.com/tc-adventureking/Taskflow/tree/v0.21.0-beta.2)。

独立 Worker 的沙箱仅复制该节点已批准的 files 原始快照、read 指定的完整 refs 和上游交付文件；行范围引用仅作为摘录传入。请显式声明构建配置、依赖模块与测试文件，不复制整个聊天目录。仍保留 2,000 文件 / 64 MiB 上限。

## 仅在 DSH 中安装

需要 DSH ≥ 0.3.0-rc.3、可从 PATH 启动的 Python 3.13+。在已初始化的桌面配置中安装。打开插件管理，添加 `dsh-taskflow-local@1.1.6`，或执行

```powershell
dsh plugin --profile desktop add dsh-taskflow-local@1.1.6
```

也可从发行页下载 TGZ 并在下载目录中执行下列命令。无需等待 Discover 收录。

```powershell
dsh plugin --profile desktop add .\dsh-taskflow-local-1.1.6.tgz
```

GitHub 源码入口为 `github:tc-adventureking/Taskflow#v1.1.6`。重新打开 DSH，在项目目录的主会话中调用 `taskflow_open`，从右侧新增标签页选择「任务拓扑」。项目目录来自 DSH 会话。侧栏通过 DSH 的受保护本地路由访问该会话，模型桥接另用带临时令牌的回环端口。

## 在 Codex 中安装

使用支持插件市场的 Codex CLI 和 Python 3.13+。在**要操作的项目根目录**运行。插件市场来自本仓库，安装命令不依赖社区目录刷新。

```powershell
codex plugin marketplace add tc-adventureking/Taskflow --ref v1.1.6
codex plugin add taskflow@taskflow-local --json
codex mcp list --json
$env:TASKFLOW_WORKSPACE = (Get-Location).Path
codex
```

新会话可以从宿主传入的项目目录或可选的 `TASKFLOW_WORKSPACE` 初始化。两者都没有时，请在会话里指定项目目录并绑定。请只授权可信的本地项目目录，启动前核对实际路径。工具调用需要宿主传递 `_meta.threadId`，可视面板需要 MCP Apps 支持。缺少工具时只能在对话里规划。

## Windows 离线包

下载发行附件 `Taskflow-v1.1.6-Windows-x64.zip`，对照 `SHA256SUMS.txt` 核验后解压，内含 Python。进入解压目录执行，按需替换示例路径。项目目录须已存在，安装目录与数据目录使用独立空目录，三者互不嵌套。

```powershell
.\setup.cmd install D:\Apps\Taskflow --workspace D:\Projects\Demo --data D:\TaskflowData
.\setup.cmd verify D:\Apps\Taskflow
codex plugin marketplace add D:\Apps\Taskflow
codex plugin add taskflow-rewrite@taskflow-rewrite-local --json
```

DSH 用户只需前两步，然后用 `dsh plugin --profile desktop add` 加上安装结果中 `dsh` 字段的完整目录路径。离线包中的 DSH 使用安装时指定的目录。Codex 支持按会话绑定，安装时指定的项目路径可作为默认值。安装程序不会自动写入个人宿主配置。升级使用新版 `setup.cmd upgrade D:\Apps\Taskflow`，回退用 `setup.cmd rollback D:\Apps\Taskflow`。变更后重新安装所选宿主的本地插件以刷新缓存，确认版本后再继续。卸载前从宿主移除对应插件，再运行 `setup.cmd uninstall D:\Apps\Taskflow`，数据目录保留。

## 让 Agent 帮你安装

> 请先检查 Windows、Python 和宿主版本，列出将使用的项目目录、插件来源和现有同名安装。等我确认后，仅安装这个宿主的 TaskFlow，验证插件列表和会话绑定。不要开启模型服务或改动旧数据。

## 第一次使用

> 请用 TaskFlow 只规划一次库存修复。重复订单只扣一次库存。列出各节点的文件、依赖和验收标准，等我确认。

检查文件和预算后再批准，交付前复读结果。npm 和 GitHub 插件将本地账本分别保存在 `%LOCALAPPDATA%\TaskFlow\v1\dsh` 和 `%LOCALAPPDATA%\TaskFlow\v1\codex`。账本可能包含任务文本、文件内容和用量。请只绑定可信项目，避免将数据目录纳入项目。插件可在绑定目录读写文件，审批不能替代系统权限隔离。默认不调用付费模型，不继承旧版 DSH 模型桥。独立模型节点需要另行部署服务并获得授权。

## 开发与复核

新插件共用 `p1/codex/plugins/taskflow/src`，DSH 适配位于 `windows/pack/dsh`。其余旧版 p1 代码仅供历史参考。在仓库根目录使用 Python 3.13 和 Node.js 24 执行

```powershell
python -B tests/manager24.py
python -B tests/batch25.py
node tests/topology26.mjs
python -B frontend/build.py
python -B -m unittest discover -s tests
node tests/test_dsh_session_root.mjs
node tests/test_layered_panel.mjs
npm pack --ignore-scripts
python -B windows/build.py python-3.13.2-embed-amd64.zip Taskflow-Windows-x64.zip
```

离线构建会验证 [Python 嵌入包](https://www.python.org/ftp/python/3.13.2/python-3.13.2-embed-amd64.zip) 的 SHA-256。需要重编面板时运行 `python -B frontend/build.py`。模拟测试不覆盖双端桌面交互、真实模型效果或性能。
