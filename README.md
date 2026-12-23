# TaskFlow · 多 Agent 团队协作与任务拓扑

**简体中文** · [English](README.en.md) · [团队协作示例](#先试一次团队协作) · [反馈](https://github.com/tc-adventureking/Taskflow/issues)

**在 Codex 或 DeepSeek Harness（DSH）里，把一个需求交给一支分工明确的 Agent 团队。** 主对话负责拆分、协调和验收。独立任务可以并行，依赖其他任务的节点会等上游通过验收再启动。点开任务图就能看到谁在等谁、交付了哪些文件、用量有没有上报。

*TaskFlow coordinates a team of coding agents in Codex and DeepSeek Harness. [Read the English setup guide →](README.en.md)*

工作区节点可批量调查、修改和测试，经理默认收到简短回执和证据路径。交付前可在原图追加需求，更新相关节点及下游，保留无关分支的验收结果。画布内直接滚轮缩放，用上下方向键或拖动右侧滑块移动。

**Windows 11 x64 · v0.21.0-beta.2 公开测试版**　[下载 Windows 安装包](https://github.com/tc-adventureking/Taskflow/releases/download/v0.21.0-beta.2/Taskflow-v0.21.0-beta.2-Windows-x64.zip) · [校验文件](https://github.com/tc-adventureking/Taskflow/releases/download/v0.21.0-beta.2/Taskflow-v0.21.0-beta.2-Windows-x64.sha256) · [版本说明](p1/beta/版本说明.md)

![Taskflow 任务拓扑示例，接口设计完成后，后端开发和回归测试分别推进，项目经理等待验收](docs/topology.png)

*图为 Codex 端离屏示例。接口设计和回归测试已通过，后端 T2 还在实现幂等写入，最终验收在等它。金额仅供展示。*

## 先试一次团队协作

[只用 DSH](#仅在-dsh-中安装) · [安装 Codex 或双端版](#手动安装) · [让 Agent 帮你安装](#让-agent-帮你安装)

安装后，在新对话里粘贴下面的请求。首次试用先看分工，确认后再执行。

> 使用 TaskFlow 并行处理，先只规划，等我确认。实现一个 Python 库存模块，重复提交同一订单只能扣一次库存。先确定函数签名和异常约定，再由两个独立节点并行交付 inventory.py 和 test_inventory.py。最后由主对话整合文件、运行测试并报告结果。请列出各节点的文件、依赖和验收条件。

如果你从第三方 Codex 目录单独安装了源码中的技能，可以先在聊天中生成分工计划。实际调度、交付和侧栏需要 Windows 完整安装包。请勿同时启用两份同名插件。

## 仅在 DSH 中安装

适用于 Windows 11 x64、DSH 桌面端（DSH ≥ 0.3.0-rc.3）。请先确认启动 DSH 的环境中能运行 `python.exe --version`，版本为 3.13 或更高。打开「插件 → 添加插件」，输入 `github:tc-adventureking/Taskflow`。也可在已初始化的桌面 profile 使用以下命令。

```powershell
dsh plugin --profile desktop add github:tc-adventureking/Taskflow
```

重新打开 DSH，在标准模式的右侧新增标签页中选择「任务拓扑」（英文环境显示 TaskFlow）。在当前对话中指定使用 Taskflow 和 DSH 模型，先试「只规划，等我确认」。执行模型任务会消耗所选模型的额度。

- 请安装仓库根包。单独复制 `p1/dsh` 会缺少 Python 运行时和看板。
- 市场安装使用 DSH 自身的模型服务，未附带 Codex CLI 和 Playwright。需要双端功能时按下文使用 Windows 发行包。同一 profile 只选一种安装方式，避免重复登记 `dsh-taskflow-local`。
- 市场安装的任务数据保存在 `%LOCALAPPDATA%\Taskflow-DSH\work\p1\shared`，与发行包的数据分开。切换安装方式前请先结束正在运行的任务并备份数据。

## 让 Agent 帮你安装

把下面整段发给能在本机执行 PowerShell 的 Agent。默认只装 Codex。**如果也用 DSH，把第一行改成“请安装 Codex 和 DSH 双端插件”。** DSH 装在自定义目录时，请另外提供已初始化的桌面 profile 路径。

```text
请在当前 Windows 用户下安装 Codex 的 Taskflow 插件。
只从 https://github.com/tc-adventureking/Taskflow/releases/tag/v0.21.0-beta.2
下载 Taskflow-v0.21.0-beta.2-Windows-x64.zip 和同名 .sha256 文件。
用 Get-FileHash -Algorithm SHA256 计算 ZIP 摘要，核对校验文件和下方固定值，任何一处不符就停止。
87d4d94e51ebcc41d83746291714d6a33c2c4736621288afe61f8e0d52cc5f88

确认 Windows 11 x64、Python 3.13+、Codex 桌面端和足够的磁盘空间。
完整解压到新的本地目录，进入含 Taskflow.cmd 的子目录。保留解压目录和安装器的配置备份。
如果已有同名插件，先确认原安装器、安装路径、CODEX_HOME 和 DSH 配置，避免覆盖开发目录或其他来源的插件。
有任务正在运行就先等它完成。使用原安装目录升级，自定义路径对所有命令追加 --target "原安装目录"。
在 PowerShell 依次执行 .\Taskflow.cmd doctor、.\Taskflow.cmd install 和 .\Taskflow.cmd verify。
如果我指定双端，给上述三个命令都加 --with-dsh。自定义 profile 时改用 --dsh-profile "实际路径"。
逐条检查退出码和自检内容。必需条件缺失、路径冲突或验证失败时停止，说明具体原因。
不要重装宿主、申请管理员权限、关闭安全策略、强制重启应用或发起付费模型测试。
完成后告诉我安装目录、宿主、版本、9 个工具与侧栏校验结果，以及新聊天如何打开拓扑。
```

## 手动安装

需要已登录的 Codex 桌面应用和 [Python 3.13+](https://www.python.org/downloads/windows/)，建议预留 2 GB 空间。安装包未签名。请使用上方发行包，GitHub 自动生成的 Source code 压缩包缺少随包依赖。

1. 将 ZIP 和校验文件下载到同一目录，在该目录打开 PowerShell。下面的命令只会校验、解压和自检。
2. 阅读自检输出。缺少可选的 Node.js 或 Edge 会影响部分代码检查或无头浏览器回归。自检通过后，选择下方的一种安装方式。

```powershell
$base = 'Taskflow-v0.21.0-beta.2-Windows-x64'
$expected = '87d4d94e51ebcc41d83746291714d6a33c2c4736621288afe61f8e0d52cc5f88'
$listed = ((Get-Content -LiteralPath "$base.sha256" -Raw).Trim() -split '\s+')[0]
$actual = (Get-FileHash -LiteralPath "$base.zip" -Algorithm SHA256).Hash
if ($actual -ne $expected -or $listed -ne $expected) { throw 'SHA-256 校验失败' }
$dir = Join-Path $env:LOCALAPPDATA ("Taskflow-Setup-" + [guid]::NewGuid().ToString('N').Substring(0,8))
Expand-Archive -LiteralPath "$base.zip" -DestinationPath $dir -ErrorAction Stop
Set-Location -LiteralPath (Join-Path $dir $base) -ErrorAction Stop
.\Taskflow.cmd doctor
if ($LASTEXITCODE -ne 0) { throw '请先解决自检问题' }
```

**只安装 Codex**

```powershell
.\Taskflow.cmd install
if ($LASTEXITCODE -ne 0) { throw '安装失败' }
.\Taskflow.cmd verify
if ($LASTEXITCODE -ne 0) { throw '验证失败' }
```

**同时安装 Codex 和 DSH**

先确认 DSH 桌面 profile 已初始化，包含 `package.json` 和 `node_modules`。非默认路径请用 `--dsh-profile "实际路径"` 替换下面所有的 `--with-dsh`。

```powershell
.\Taskflow.cmd doctor --with-dsh
if ($LASTEXITCODE -ne 0) { throw '双端自检失败' }
.\Taskflow.cmd install --with-dsh
if ($LASTEXITCODE -ne 0) { throw '双端安装失败' }
.\Taskflow.cmd verify --with-dsh
if ($LASTEXITCODE -ne 0) { throw '双端验证失败' }
```

默认安装到 `%LOCALAPPDATA%\Taskflow`。自定义目录时给每条命令追加相同的 `--target "安装目录"`。安装器备份配置并登记本地插件，无需全局安装 CLI。验证会检查 9 个 MCP 工具、缓存与侧栏资源，双端安装还会核对 DSH 登记。它不会调用模型。

## 第一次使用

在 Codex 新聊天中启用「任务拓扑」，或在 DSH 标准模式的右侧新增标签页中选择「任务拓扑」。旧会话可能缓存了工具定义，必要时正常退出并重新打开应用。

> 使用 Taskflow 并行处理。在隔离工作区交付一份 greeting.md，内容仅为“欢迎参加试用”。由项目经理决定是否拆分，完成后给我文件路径和验证结果。不要联网，不修改原仓库。

- 说「并行处理」使用 Taskflow 拓扑。说「子 Agent」使用 Codex 原生委派。简单任务可能由经理直接完成。
- 默认在后台执行和重试。点节点查看任务、交流、产物，用「更多」查看用量和验收。点「返回拓扑」恢复原来的缩放和位置。
- 普通任务自动推进。只想先看计划时说「只规划，等我确认」。需要 DSH 可见预览时，主动点击「查看候选预览」。
- 真实任务会使用所选模型的额度。积分按已上报的用量折算，缺测时标示已知小计。只有指定预算后才显示目标和余额，实际扣费以账单为准。

## 升级、卸载与反馈

升级时等任务结束，在新版解压目录沿用原安装路径和宿主配置。卸载时在保留的解压目录执行 `.\Taskflow.cmd uninstall`，自定义安装应附上原 `--target`。卸载保留项目数据和配置备份。遇到同名开发插件冲突时请停止，避免手动删除配置。

本版通过 [264 项离线回归和四种宽度的离屏测试](docs/verification-beta2.md)。DSH 适配以 Windows 桌面版 0.3.0-rc.4 为对照。新版双端真实桌面交互、DSH 整窗反复弹出问题及第二台 Windows 设备仍待验证。系统与宿主的强制授权仍然生效。

[详细使用说明](p1/beta/使用说明.md) · [反馈模板](p1/beta/试用反馈.md) · [提交问题](https://github.com/tc-adventureking/Taskflow/issues) · [第三方声明](notices/README.txt)

反馈时请勿上传账号凭证、配置备份、原始对话或私有项目文件。

## 许可

TaskFlow 原创代码使用 [MIT 许可证](LICENSE)。第三方组件沿用各自的许可，详见[第三方声明](notices/README.txt)。[安全反馈](SECURITY.md)
