# TaskFlow · Multi-agent workflows for Codex and DeepSeek Harness

[简体中文](README.md) · **English** · [Install for DSH](#deepseek-harness-only) · [Install for Codex or both](#codex-or-both-desktop-apps) · [Report an issue](https://github.com/tc-adventureking/Taskflow/issues)

**Give one coding task to a team and follow the handoffs in one chat.** The lead agent decides what to delegate, which files each worker owns, and what counts as done. Independent tasks can run in parallel. A dependent task waits until its prerequisites pass their checks.

![A four-node inventory workflow. Interface design and regression work are complete. The lead is waiting for the backend worker.](docs/topology.png)

*Offscreen Codex example. The dotted edge shows why the lead is waiting for T2. Token counts and costs here are illustrative.*

## Try a team workflow

After installation, open a new chat and paste this request. It asks for a plan before any implementation work.

> Use TaskFlow (并行处理) to plan a Python inventory module. Submitting the same order twice must decrement stock only once. Agree on the function signature and error behavior first. Assign inventory.py and test_inventory.py to two independent workers in parallel. Have the lead integrate the files, run the tests, and report the result. Show dependencies, file owners, and acceptance criteria. Wait for my approval before starting.

Review the plan. The two workers should use the same interface and own different files. After you approve execution, open a node to inspect its messages, files, attempts, and reported usage. Hosts may require additional permissions. Model calls consume quota, including planning. Missing usage means unknown.

| What you want | What to install |
| --- | --- |
| DSH desktop with DSH models | Install the repository root in DSH. No separate Codex CLI required. |
| Codex desktop, optionally alongside DSH | Use the Windows release below. It includes the CLI and Playwright Core. |
| A file ownership and dependency plan in chat | The standalone Codex skill can draft a plan without a local TaskFlow server. Execution and the board require the desktop setup. |

Use one installation per host profile. Disable a standalone copy before installing the full plugin. The board and parts of the installer use Chinese labels.

## DeepSeek Harness only

Use Windows 11 x64, DSH desktop 0.3.0-rc.3 or later and Python 3.13+. Check that `python.exe --version` works in the environment that starts DSH.

In **Plugins → Add plugin**, enter `github:tc-adventureking/Taskflow`. Alternatively, run this with an initialized desktop profile.

```powershell
dsh plugin --profile desktop add github:tc-adventureking/Taskflow
```

Restart DSH. In Standard mode, add **TaskFlow** (任务拓扑 on Chinese systems) to the right sidebar and choose a DSH model in the current chat. The repository root includes the Python bridge and prebuilt board. Copying only `p1/dsh` omits both.

This installation stores local work under `%LOCALAPPDATA%\Taskflow-DSH\work\p1\shared`. The Windows release uses a separate work directory. Finish active tasks and back up local data before switching.

## Codex or both desktop apps

Workspace nodes can batch investigation, edits and tests. The lead receives short receipts and evidence paths by default. Before delivery, revising the graph reruns affected nodes and their dependents while preserving independent results. Credits reflect reported usage. A balance appears only for an explicit budget. Use the wheel over the board to zoom and the arrow keys or right scrollbar to move vertically.

**Windows 11 x64 · v0.21.0-beta.2** · [Installer ZIP](https://github.com/tc-adventureking/Taskflow/releases/download/v0.21.0-beta.2/Taskflow-v0.21.0-beta.2-Windows-x64.zip) · [SHA-256 file](https://github.com/tc-adventureking/Taskflow/releases/download/v0.21.0-beta.2/Taskflow-v0.21.0-beta.2-Windows-x64.sha256) · [Release page](https://github.com/tc-adventureking/Taskflow/releases/tag/v0.21.0-beta.2)

Use a signed-in Codex desktop app with local plugin and sidebar support, [Python 3.13+](https://www.python.org/downloads/), and about 2 GB free. The ZIP is unsigned. The auto-generated source archives omit bundled dependencies. Download both linked files to the same folder, open PowerShell there, and verify the release before installing.

```powershell
$base = 'Taskflow-v0.21.0-beta.2-Windows-x64'
$expected = '87d4d94e51ebcc41d83746291714d6a33c2c4736621288afe61f8e0d52cc5f88'
$listed = ((Get-Content -LiteralPath "$base.sha256" -Raw).Trim() -split '\s+')[0]
$actual = (Get-FileHash -LiteralPath "$base.zip" -Algorithm SHA256).Hash
if ($actual -ne $expected -or $listed -ne $expected) { throw 'SHA-256 mismatch' }
$dir = Join-Path $env:LOCALAPPDATA ("Taskflow-Setup-" + [guid]::NewGuid().ToString('N').Substring(0,8))
Expand-Archive -LiteralPath "$base.zip" -DestinationPath $dir -ErrorAction Stop
Set-Location -LiteralPath (Join-Path $dir $base) -ErrorAction Stop
.\Taskflow.cmd doctor
if ($LASTEXITCODE -ne 0) { throw 'Resolve the doctor checks first' }
```

Resolve any required checks first. Node.js and Edge are optional for some code and browser checks. Pick **one** installation path.

**Codex only**

```powershell
.\Taskflow.cmd install
if ($LASTEXITCODE -ne 0) { throw 'Installation failed' }
.\Taskflow.cmd verify
if ($LASTEXITCODE -ne 0) { throw 'Verification failed' }
```

**Codex and DSH** require an initialized DSH desktop profile. For a custom profile, append `--dsh-profile "path"` to each command below.

```powershell
.\Taskflow.cmd doctor --with-dsh
if ($LASTEXITCODE -ne 0) { throw 'Resolve the doctor checks first' }
.\Taskflow.cmd install --with-dsh
if ($LASTEXITCODE -ne 0) { throw 'Installation failed' }
.\Taskflow.cmd verify --with-dsh
if ($LASTEXITCODE -ne 0) { throw 'Verification failed' }
```

The default location is `%LOCALAPPDATA%\Taskflow`. For a custom directory, use the same `--target "path"` throughout. The installer backs up configuration and creates the machine-specific MCP configuration. Verification checks nine MCP tools, cached files, sidebar resources, and optional DSH registration without calling a model.

## Reading the board

| Label | Meaning |
| --- | --- |
| 任务拓扑 / 团队 | Task graph / team |
| 执行中 / 等待 / 已通过 | Running / waiting / accepted |
| 更多 / 返回拓扑 | Usage and checks / return to the graph |
| 查看候选预览 | Open the candidate preview in DSH |

Use **TaskFlow** and **并行处理** for a managed run. An explicit request for a “subagent” can select native delegation instead. Simple tasks may stay with the lead. A new chat or a normal app restart can help if an older chat has cached tool definitions.

## Updates and feedback

Let running work finish before upgrading. Keep the extracted setup folder and reuse its options. For the Windows package, run `.\Taskflow.cmd uninstall` with the original target and host options to remove the plugin. Project data and configuration backups are retained. Do not delete conflicting installations manually.

The [beta 2 checks](docs/verification-beta2.md) covered 264 offline tests and four board widths. Testing on a second Windows machine and live dual-host checks, including repeated DSH window pop-ups, remain outstanding. Include host and Python versions and a minimal reproduction in [issues](https://github.com/tc-adventureking/Taskflow/issues). Keep chats, private files, credentials and configuration backups out of public reports.

[Security](SECURITY.md) · [Chinese user guide](p1/beta/使用说明.md) · [MIT license](LICENSE) for original TaskFlow code · [Third-party notices](notices/README.txt)
