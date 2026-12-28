# TaskFlow · Windows x64

[中文](README.md) · [Release and checksums](https://github.com/tc-adventureking/Taskflow/releases/tag/v1.1.6)

**TaskFlow 1.1.6.** Plan work in the current session, inspect dependencies, approve revisions and check delivered files. Finish older runs and disable duplicate integrations before installing. This release uses a separate ledger from 0.x.

**Silent workers and reports.** Each DSH attempt and plan review uses an isolated ephemeral model session without registering a desktop chat. Open a node to read its files. Final review joins all leaves and runs integration checks. Merge writes `output.md` at the project root, using a declared report when provided or a generated summary otherwise. Preview before merging. Rollback restores the previous report.

**Workspaces and layout.** Codex persists one workspace per host thread. Inspect it with `taskflow_pm_context`. Set `root` to an existing absolute project directory with `taskflow_bind_workspace` and verify the path in the panel. Unfinished runs block changes with `workspace_busy`. Switching roots keeps files and history in place. The DSH desktop plugin uses the host session directory.

Both panels use bundled elkjs for layered layout and orthogonal routing. When A → B → C exists, the canvas hides A → C by default. Expand the hidden edges to inspect all dependencies without moving the nodes. The inspector, editor and task inputs always retain the full dependency list. Drag to move a node, click or press Enter to inspect it. Progress and usage updates preserve manual placement. Automatic layout supports undo.

**Delivery checks** run on the combined results and again before merge in Codex and DSH. Supply plan-level `required` and `tests` with assertions reading every `file:relative/path` and every fileless terminal node ID, or pin a trusted unittest under `TF_TEST_ROOT`. Declarative assertions compare data. Use a trusted suite for runtime behavior. Missing or failing checks block delivery.

**Codex approval** uses a local policy for authorized sandbox plans. Model use still requires `authorizeModels=true`. Set `confirm=true` for manual approval. This does not grant workspace or OS permissions.

**DSH automatic review** opens the graph for the current session. Simple local constants use rules. Other plans go to an isolated read-only reviewer and may incur model costs. Keep secrets out of the plan. Set TF_REVIEW_MODEL to a discovered provider/model or pass confirm=true for manual approval. A rejected or unanswered initial request can enter read-only replanning without executing the original work. This does not approve operating system permissions.

![Simulated review of a price comparison](https://raw.githubusercontent.com/tc-adventureking/Taskflow/v1.1.6/docs/graph-v1.png)

Independent workers receive only approved output-file snapshots (files), full references selected by read, and upstream artifacts. Range references stay excerpts; explicitly declare the required build configuration, dependencies and tests. The whole chat directory is never copied. The 2,000-file / 64 MiB sandbox limits remain.

## DeepSeek Harness

Use Windows 11 x64, DSH >= 0.3.0-rc.3 and Python 3.13+ on PATH. From an initialized desktop profile, run `dsh plugin --profile desktop add dsh-taskflow-local@1.1.6`. Alternatively, download the release TGZ and run `dsh plugin --profile desktop add .\dsh-taskflow-local-1.1.6.tgz`. Reopen DSH, ask for `taskflow_open` in the main project session and add 任务拓扑 to the right sidebar. The package binds to the DSH session directory and uses a protected loopback route.

## Codex

Use Python 3.13+ on PATH. In PowerShell, start in the project directory you intend to authorize.

```powershell
codex plugin marketplace add tc-adventureking/Taskflow --ref v1.1.6
codex plugin add taskflow@taskflow-local --json
codex mcp list --json
$env:TASKFLOW_WORKSPACE = (Get-Location).Path
codex
```

A new Codex thread may use the host project path or optional TASKFLOW_WORKSPACE. If neither is available, bind the authorized directory explicitly before starting a run. Requires host-provided thread IDs for tools and MCP Apps for the embedded board. Try “Use TaskFlow to plan duplicate-order protection. Show file owners and acceptance checks, then wait for my approval.”

## Scope

Review proposed paths and costs before approving. The plugin can read and write the bound workspace. Task data including file contents may remain under `%LOCALAPPDATA%\TaskFlow\v1` in separate host ledgers. Keep this directory outside the project. Additional model calls require separate deployment and authorization. The offline Windows ZIP includes Python. Its DSH runtime uses the configured directory, while Codex supports per-thread binding. See the [setup and verification commands](README.md#windows-离线包). Desktop interaction, paid model quality and performance are outside the simulated checks.
