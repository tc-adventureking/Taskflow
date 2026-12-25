# TaskFlow v1.1 架构与边界规范：真并行独立会话 Worker

> 本文档作为 `feat/v1.1-parallel-workers` 分支的**唯一权威规格说明书（Source of Truth）**。
> 所有编码均由 Codex CLI 在严格监督 LOOP 下按本文档执行，任何偏离本文档边界的改动一律打回。

---

## 1. 目标与非目标

### 1.1 核心目标
1. **真正的并发执行提速**：支持同时拉起多个（默认上限 `limit <= 4`）**独立 Agent 会话与模型**并行处理无依赖关系的子任务，摆脱单主会话串行瓶颈。
2. **经理自主判断，不写死模板**：`taskflow_pm_context` 向经理暴露本机真实可用的 Worker 能力、模型、并发上限与历史表现；经理自主权衡是否采用 `direct`（直做）、`mixed`（人机/多会话混排）或 `multi`（全并行），并在 `managerReason` 中说明依据。
3. **双宿主原生一致**：Codex 与 DSH 共享同一套 Python 引擎核心、MCP 协议和看板 UI，不出现功能分叉。
4. **严格继承并强化安全底座**：保留现有 DAG 调度、`files` 独占写权、审批门禁、集成断言、`decisionRequest` 故障恢复、原子 `merge`/`rollback` 与租约清理，**零回归**。

### 1.2 明确非目标（防偏移红线）
- **禁止**让 Worker 直接修改用户绑定的工作区根目录（`self.root`）。
- **禁止**绕过审批门禁直接启动外部 CLI 或模型会话（含外部 Worker 的计划必须经用户批准）。
- **禁止**通过 MCP 参数传入任意可执行文件路径、Shell 命令或环境变量覆盖（延续“No command line comes from MCP”原则）。
- **禁止**破坏现有卡片尺寸（`212×128` / `147px`）、拓扑布局算法或现有测试契约（`manager24` / `batch25` / `topology26` / `appearance27`）。

---

## 2. 总体项目架构

```mermaid
flowchart TD
    Host["宿主会话 (Codex / DSH 主经理)"] -->|MCP JSON-RPC| Server["server.py (工具与资源入口)"]
    Server --> Engine["core.py (Engine 状态机 / 事务账本)"]

    Engine --> Discovery["worker_discovery.py (新增: 本机 Worker 能力探测)"]
    Engine --> Planner["planner.py + routing.py (DAG 调度 / 路由 / 预算)"]
    Engine --> Sandbox["attempt_sandbox.py (新增: 隔离工作区构建与白名单回收)"]

    Engine -->|launch 并发线程| ExecManual["manual (经理主会话 commit)"]
    Engine -->|launch 并发线程| ExecWS["workspace (work_runner.py 受信任脚本)"]
    Engine -->|launch 并发线程| ExecChat["provider=chat (provider.py 单轮无工具兼容)"]
    Engine -->|launch 并发进程| ExecCodex["provider=codex (新增: codex_worker.py 独立 Codex CLI 会话)"]
    Engine -->|launch 并发线程| ExecAgent["provider=agent (新增: agent_worker.py 多模型 API 工具循环)"]

    ExecCodex --> Sandbox
    ExecAgent --> Sandbox
    Sandbox -->|仅回收声明的 files 白名单| Integrate["core.py integrate() -> assertions() -> final()"]
    Integrate -->|review 验收通过| Apply["core.py prepare() + apply() (原子落盘/回滚)"]
    Engine -->|snapshot / status| Board["board.html (实时展示并发会话状态/模型/耗时)"]
```

### 2.1 模块职责划分（精确到文件）

| 模块路径 | 变更类型 | 单一职责与边界 |
| :--- | :--- | :--- |
| `p1/codex/plugins/taskflow/src/worker_discovery.py` | **新增** | 探测本机可用的 `codex.exe` 与 API Agent 能力（带短时缓存）；不接受 MCP 路径注入；只输出只读事实声明。 |
| `p1/codex/plugins/taskflow/src/attempt_sandbox.py` | **新增** | 为每个并行 attempt 构建隔离工作目录（剥离 `.env`/`.ssh`/`.codex`/`.git` 等敏感项，注入项目上下文与上游 `done` 产物）；执行结束后按 `n['files']` 白名单回收输出，拒绝符号链接/硬链接/超限文件。 |
| `p1/codex/plugins/taskflow/src/codex_worker.py` | **新增** | 封装 `codex.exe exec --ephemeral --approve-for-me -C <sandbox> [-m <model>] [--effort <effort>]` 执行器；通过 Windows Job Object 管理子进程树生命周期，支持超时强杀与取消通知，解析 stdout/stderr 摘要与用量元数据。 |
| `p1/codex/plugins/taskflow/src/agent_worker.py` | **新增 (Phase 2)** | 多模型 API Agentic Loop 执行器；在 `attempt_sandbox` 内提供受限 4 工具（读文件、列目录、补丁修改、可选受限校验），强制 `maxTurns` / `timeoutSeconds` / 预算上限。 |
| `p1/codex/plugins/taskflow/src/core.py` | **扩展** | 在 `snapshot()`、`context`、`pump()`、`launch()`、`finish()` 中接入 `codex` / `agent` provider；在 `revoke` / `stop` / `hold` 时通知运行中的 Worker 终止进程树。 |
| `p1/codex/plugins/taskflow/src/routing.py` | **扩展** | 将 `worker_discovery` 事实并入 `facts()`；扩展 `supports()` 与 `validate()` 支持 `provider in ('chat', 'codex', 'agent')`；保持原有 `chat` 行为 100% 兼容。 |
| `p1/codex/plugins/taskflow/src/controls.py` | **小幅扩展** | `recovery(upgrade / takeover / retry / stop)` 兼容 `codex` 与 `agent` 节点的模型/effort 升级与经理接管。 |
| `p1/codex/plugins/taskflow/src/server.py` & `windows/pack/dsh/tools.json` | **同步更新** | 同步更新 `taskflow_pm_context`、`taskflow_propose`、`taskflow_pm_start`、`taskflow_pm_recover` 的字段说明（`provider`、`timeoutSeconds`、`maxTurns`）。 |
| `frontend/src/*` & `board.html` | **轻量增强** | 节点卡片与检视抽屉展示并行会话的 `provider`、`model`、`effort`、已耗时与回收摘要（**保持 212×128 卡片几何不变**）。 |
| `windows/install.py` & `windows/build.py` | **同步检查** | 确保打包清单包含新增 `.py` 模块，且离线安装包与 npm 包（DSH）均能正常透传 `TF_ENABLE_CODEX_WORKER` / `TF_CODEX_BIN` 等环境变量。 |

---

## 3. 两种真并行 Worker 协议设计

### 3.1 Phase 1：`provider='codex'`（独立 Codex CLI 会话 Worker）

- **探测与启用策略**：
  - 由环境变量 `TF_ENABLE_CODEX_WORKER` 控制开关（默认部署启用或按探测自动可用；设为 `0` 强制关闭）。
  - 可执行文件解析顺序（**绝不从 MCP 参数读取**）：
    1. `TF_CODEX_BIN`（需绝对路径、非软链/junction、文件名为 `codex.exe`）
    2. 本机 Codex App 安装目录：`C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe`
    3. VS Code Codex 扩展：`%USERPROFILE%\.vscode\extensions\openai.chatgpt-*\bin\windows-x86_64\codex.exe`
    4. `PATH` 中可解析的 `codex.exe`
- **子进程调用约定**：
  - 命令形态：`codex.exe exec --ephemeral --approve-for-me -C <sandbox_dir> [-m <model>] [-c model_reasoning_effort=<effort>] <prompt>`
  - **关键约束**：`--approve-for-me` 已隐含 `workspace-write` 沙箱，**严禁**同时传 `--sandbox workspace-write`（已验证会冲突报错）。
  - `--ephemeral` 确保子会话不污染用户的 Codex 聊天历史。
  - **进程树强杀**：外层通过独立的 Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）托管，确保超时、`stop`、`hold`、`revise` 或主进程崩溃时，整个进程树（含 Codex 拉起的子进程）瞬间干净退出。
- **提示词与上下文封装**：
  - 提示词明确约束：任务目标 `n['task']`、允许修改/产出的目标文件清单 `n['files']`、上游节点产出摘要、以及严禁修改清单外关键文件的说明。
  - 只允许在 `<sandbox_dir>` 内工作。
- **超时与配额**：
  - 节点可选声明 `timeoutSeconds`（整数，默认 `300`，合法区间 `30..600`）。
  - 节点可选 `model`、`effort`、`fallbacks`、`routing`，复用 `routing.py` 现有降级/重试/升级体系。

### 3.2 Phase 2：`provider='agent'`（多模型 API Agentic Loop Worker）

- **定位**：不依赖本地 Codex CLI，直接通过部署配置的 OpenAI-compatible 端点（`TF_CHAT_PORT` / `TF_AGENT_ENDPOINT`）驱动任意模型（DeepSeek / GPT / Gemini / 本地模型等）执行多轮编码闭环。
- **受限工具集（全部绑定在 `<sandbox_dir>` 且经 `core.clean()` 校验）**：
  1. `list_files(path?)`：列出隔离目录内非敏感文件。
  2. `read_file(path, start?, count?)`：按行读取隔离目录内文件。
  3. `write_file(path, content)` / `patch_file(path, find, replace)`：**仅允许写入 `n['files']` 白名单内的路径**，越权立即返回工具错误。
  4. `finish(summary)`：声明完成并提交简短总结。
- **硬边界**：
  - `maxTurns`：默认 `12`，上限 `24`。
  - `timeoutSeconds`：默认 `180`，上限 `600`。
  - 每轮 API 调用的 token/credits 实时累加，任一轮触发预算上限即刻中止并返回 `budget_exceeded`。

---

## 4. 隔离工作区与白名单回收协议（`attempt_sandbox.py`）

1. **目录位置**：位于 `self.store / <run_id> / <attempt_id> / sandbox`（天然在 `self.root` 之外，满足 `Engine.__init__` 隔离不变量）。
2. **基线构建**：
   - 将 `self.root` 中非敏感、非巨型、非构建缓存的文件复制到 `sandbox`（默认跳过 `.git`、`.codex`、`.ssh`、`.env`、`.env.*`、`*.pem`、`*.key`、`*.pfx`、`node_modules`、`__pycache__`、`.venv`、`dist`、`outputs`、`work` 等目录/文件，且单文件超过 `4MB` 或包含符号链接/junction 一律跳过）。
   - 将上游已完成节点（`n['needs']`）在当前 `run` 中产出的最新 `files` 覆盖写入 `sandbox`，确保下游 Worker 看到的是最新上游代码而不是旧的 `self.root`。
   - 若节点声明了 `refs`，确保所有引用文件完整落盘。
3. **白名单回收（核心安全边界）**：
   - Worker 正常退出后，引擎**只读取 `n['files']` 中声明的路径**，逐一经过 `core.clean()` 检查（无符号链接、无硬链接 `st_nlink == 1`、UTF-8 可解码、`<= 4MB`）。
   - 若 `n['files']` 中有文件不存在且无删除语义 → 标记失败 `missing_outputs`。
   - Worker 在 `sandbox` 中产生的其他未声明改动（例如临时测试文件、缓存）**绝对不会被合并进 `s['done']` 或 `self.root`**，仅记录路径列表到 `attempt.workerMeta.ignoredChanges` 供审计。
4. **清理策略**：
   - `attempt` 结束且结果已写入账本后，清理大体积 `sandbox` 目录（保留轻量日志/元数据），防止磁盘膨胀。

---

## 5. 经理自主决策契约（Manager Autonomy）

- `taskflow_pm_context()`（空参）在现有返回字段基础上新增 `workers` 块：
  ```json
  {
    "workers": {
      "codex": {
        "available": true,
        "source": "windowsapps",
        "version": "0.180.0-alpha.5.1",
        "maxConcurrency": 4,
        "supportsEffort": true
      },
      "agent": {
        "available": false,
        "reason": "disabled",
        "models": [],
        "maxTurns": 24,
        "maxConcurrency": 4
      }
    }
  }
  ```
- **决策自由度**：
  - 引擎不强制规定“超过 N 个文件就必须并行”，而是把事实（可用 Worker、并发槽位、历史成功率与平均耗时、`planner.decide()` 的工期对比）交给经理。
  - 小任务 / 强耦合改动 → 经理选 `direct` 自己直接完成；
  - 多模块独立任务 → 经理拆分互不重叠的 `files`，为适合并行的节点指定 `who='worker'` + `provider='codex'`（或 `'agent'`），并可保留集成/审查节点为 `who='manager'`（即 `mixed` 模式），在 `managerReason` 中写清拆分与并行理由，交由用户审批后并发拉起。

---

## 6. 八条不可违背的安全与质量红线（监督审计清单）

Codex 每次提交前，我都会按以下 8 条红线做逐项核验：

1. **零直写根目录**：任何并发 Worker 无论成功、失败、超时或被强杀，都绝不能修改 `self.root` 下任意一个字节；所有真实落盘只发生在 `merge` 的原子 `apply()`。
2. **独占写权与白名单回收**：跨节点 `files` 冲突在 `snapshot()` 阶段即拒绝；回收阶段只认 `n['files']`，彻底免疫越权修改。
3. **无 MCP 命令注入**：`codex.exe` 路径与 API 端点绝不来自 MCP 入参。
4. **审批门禁不可旁路**：包含 `provider in ('chat', 'codex', 'agent')` 的计划必须强制设置 `authorizeModels: true`（或等价授权）并进入 `approval` 阶段等待用户批准。
5. **可中断与无孤儿进程**：`stop`、`hold`、`revise`、超时必须通过 Job Object / 终止句柄可靠杀死子进程树，并正确完成 `draining` 槽位回收。
6. **故障可闭环恢复**：Worker 失败后进入 `repair`/`blocked`，`decisionRequest` 完整暴露错误与失败产出，支持 `inspect` / `upgrade` / `takeover` / `retry` / `stop`。
7. **双宿主与打包一致**：Codex 插件、DSH 插件（含 `tools.json`）、离线 `windows/install.py` 与 `board.html` 全部同步。
8. **全量零回归**：现有全部测试套件（`manager24`、`batch25`、`test_p0_fixes`、`test_p1_fixes`、`test_dsh_offline_p0`、`test_dsh_p1`、`test_inspection_p0`、`topology26`、`appearance27`）100% 通过 + 新增真并行专项测试（并发耗时验证、隔离越权拦截、超时强杀、故障升级/接管、真实 `codex.exe` 端到端冒烟）。

---

## 7. 分阶段实施与监督 LOOP 节奏

| 阶段 | 交付内容 | 验收门禁 |
| :--- | :--- | :--- |
| **Phase 0（准备）** | 从 `main` 新建 `feat/v1.1-parallel-workers` 分支，将本文档落盘到 `docs/architecture-v1.1-parallel-workers.md` 作为仓库内规格。 | 分支干净，规格文档就位。 |
| **Phase 1（Codex CLI 真并行）** | 实现 `worker_discovery.py`、`attempt_sandbox.py`、`codex_worker.py`；接入 `core.py` / `routing.py` / `controls.py` / `server.py` / `tools.json`。 | 单元测试（mock CLI 并发、越权拦截、超时强杀、故障恢复）+ **真实 `codex.exe` 2 路并发冒烟测试**通过。 |
| **Phase 2（多模型 API Agentic Loop）** | 实现 `agent_worker.py` 并接入同一套 `attempt_sandbox` 与预算/路由体系。 | 模拟多轮 tool-use 并发测试、越权写拦截测试、超步数/超预算中止测试通过。 |
| **Phase 3（看板展示与双宿主收口）** | 看板卡片/检视抽屉展示实时并行会话信息；同步 `windows/install.py`、`windows/build.py`；全量回归 + 真实 Chrome 视觉验收。 | 全部旧测试 + 新测试 100% 绿灯，准备 PR / 发布 `v1.1.0`。 |

---

请确认这份架构与边界规范是否符合你的预期（比如是否直接按 **Phase 0 → Phase 1 → Phase 2 → Phase 3** 一气呵成，还是先做到 **Phase 1** 验收后再进 Phase 2）。确认后我立即拉分支、把文档写入仓库，并启动 Codex 监督 LOOP。
