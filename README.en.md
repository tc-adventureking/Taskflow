# TaskFlow · Windows x64

[中文](README.md) · [Release and checksums](https://github.com/tc-adventureking/Taskflow/releases/tag/v1.1.1)

**1.1.1 is a release candidate.** Plan work in the current session, inspect dependencies, approve revisions and check delivered files. Finish older runs and disable duplicate integrations before installing. This release uses a separate ledger from 0.x.

![Simulated review of a price comparison](https://raw.githubusercontent.com/tc-adventureking/Taskflow/v1.1.1/docs/graph-v1.png)

Independent workers receive only approved output-file snapshots (files), full references selected by read, and upstream artifacts. Range references stay excerpts; explicitly declare the required build configuration, dependencies and tests. The whole chat directory is never copied. The 2,000-file / 64 MiB sandbox limits remain.

## DeepSeek Harness

Use Windows 11 x64, DSH >= 0.3.0-rc.3 and Python 3.13+ on PATH. From an initialized desktop profile, run `dsh plugin --profile desktop add dsh-taskflow-local@1.1.1` once available on npm. Alternatively, download the release TGZ and run `dsh plugin --profile desktop add .\dsh-taskflow-local-1.1.1.tgz`. Reopen DSH, ask for `taskflow_open` in the main project session and add 任务拓扑 to the right sidebar. The package binds to the DSH session directory and uses a protected loopback route.

## Codex

Use Python 3.13+ on PATH. In PowerShell, start in the project directory you intend to authorize.

```powershell
codex plugin marketplace add tc-adventureking/Taskflow --ref v1.1.1
codex plugin add taskflow@taskflow-local --json
codex mcp list --json
$env:TASKFLOW_WORKSPACE = (Get-Location).Path
codex
```

Set the workspace before launching each host process. Restart with a new binding when switching projects. Requires host-provided thread IDs for tools and MCP Apps for the embedded board. Try “Use TaskFlow to plan duplicate-order protection. Show file owners and acceptance checks, then wait for my approval.”

## Scope

Review proposed paths and costs before approving. The plugin can read and write the bound workspace. Task data including file contents may remain under `%LOCALAPPDATA%\TaskFlow\v1` in separate host ledgers. Keep this directory outside the project. Additional model calls require separate deployment and authorization. The offline Windows ZIP includes Python and supports fixed workspace installations. See the [setup and verification commands](README.md#windows-离线包). Desktop interaction, paid model quality and performance are outside the simulated checks.
