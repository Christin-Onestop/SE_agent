# 任务编排层（orchestration）

> 更新：2026-12-17。由原 `assignment-2` 的 `orchestrator` 迁入并改写导入，模块地图与状态以 `src/se_agent/orchestration/` 为准；迁入映射见 [10-migration.md](10-migration.md)，取舍见 [ADR-0003](adr/0003-adopt-assignment2-orchestrator.md)。

## 1. 定位与边界

编排层接收需求层产出的 `DesignSpecification`（或兼容的 JSON / Markdown 规格），完成：

1. 规格导入与规范化（计算 `content_hash`，不编造缺失的验收条件）；
2. 任务分解、质量审核与修订（LangGraph 调度三个模型角色）；
3. 人工批准计划并导出可执行计划；
4. 按依赖 DAG 调度任务，调用执行 Agent 生成文件与证据；
5. 人工验收（核对证据与哈希）、退回、重试、暂停/恢复；
6. 导出交接包并**离线**校验（清单、规格/计划哈希、产物哈希、验收记录）。

不在本层范围内：重新设计产品需求、保证模型生成代码的业务正确性、代替人工验收、正式交付验收（由下游独立负责）。

## 2. 端到端流程

```mermaid
flowchart TD
    A[设计规格 JSON / Markdown] -->|import-spec| B[规范化规格<br/>schema 0.1 + content_hash]
    B --> C[quality-decompose<br/>分解 → 审核 ↔ 修订]
    C --> D{评分达阈值且无覆盖缺口?}
    D -->|是| E[awaiting_confirmation]
    D -->|否，修订次数用尽| F[needs_manual]
    E --> G[人工批准<br/>confirm-plan / 规格审批页]
    F -->|核对意见后人工决定| G
    G --> H[Orchestrator 加载计划 + SQLite]
    H --> I[按依赖放行任务<br/>blocked → ready]
    I -->|agent-run| J[执行 Agent<br/>生成文件 + evidence.json]
    J --> K{人工验收<br/>文件集合 + SHA-256}
    K -->|accept| L[done，解锁下游]
    K -->|reject| M[failed → retry]
    L --> N[export-handoff]
    N --> O[verify-handoff 离线校验]
```

参与角色与实现位置：

| 角色 | 位置 | 说明 |
|---|---|---|
| 分解 Agent | `quality.py` → `agent.decompose` | 单次模型调用，把规格拆成任务计划 JSON |
| 审核 Agent | `quality.py` → `agent.review_plan` | 五维评分（coverage/granularity/description/acceptance/duplication）+ findings |
| 修订 Agent | `quality.py` → `revision_node` | 根据 findings 与覆盖缺口重写完整计划，保持 plan_id/spec_id/requirement_ids 不变 |
| 执行 Agent | `agent_executor.py` | 按任务卡与依赖产物生成声明文件，保存原始响应、文件与 SHA-256 |
| 人工 | `spec_ui.py` / `dashboard.py` / CLI | 批准计划、验收/退回、暂停/恢复、验收证据说明 |
| 编排引擎 | `engine.py` | 确定性状态机；模型与人工只能通过它迁移状态 |

当前没有独立的后台多 Agent 进程：分解/审核/修订是 LangGraph 状态图里的三次模型调用，执行 Agent 是按任务触发的一次模型调用。

## 3. 任务状态机

```mermaid
stateDiagram-v2
    [*] --> blocked
    blocked --> ready: 依赖全部 done（程序解锁）
    ready --> running: start
    running --> awaiting_acceptance: submit_result（提交 evidence）
    awaiting_acceptance --> done: accept（人工 + 证据/hash 校验）
    awaiting_acceptance --> failed: reject（人工退回）
    running --> failed: fail（执行失败）
    failed --> ready: retry（依赖已满足）
    failed --> blocked: retry（依赖未满足）
    ready --> paused: pause
    blocked --> paused: pause
    running --> paused: pause（只阻止后续提交，不中断已发出的模型请求）
    failed --> paused: pause
    paused --> ready: resume（依赖已满足）
    paused --> blocked: resume（依赖未满足）
    done --> [*]
```

关键规则（均有离线单测）：

- 状态与事件在同一个 SQLite `BEGIN IMMEDIATE` 事务中写入；
- 更新使用 CAS（`WHERE task_id=? AND status=? AND attempts=?`），并发 `start` 只有一个成功；
- `Orchestrator(..., recover_running=True)` 在服务启动时把遗留的 `running` 任务标记为 `failed` 并写明原因，不会永久卡死；
- `done` 后由程序解锁下游 `blocked → ready`；任何任务都不能绕过未完成的前置；
- 状态库绑定计划内容签名（`plan_identity`）：计划改动后必须换用新的状态库，避免旧状态套新计划。

## 4. 证据链与不变量

| 环节 | 不变量 | 实现位置 |
|---|---|---|
| 计划校验 | 任务编号唯一；类型合法；必须声明 outputs 与 acceptance；产物路径不得为绝对路径/`..`/盘符/反斜杠/`~`；每个产物只有一个负责人；引用需求均已声明且全部需求被任务覆盖；依赖无环 | `plan.py::validate_plan` |
| 规格契约 | `schema_version=0.1`；需求编号唯一、优先级 Must/Should/Could；description/acceptance 非空；模块/接口引用存在；生成 `content_hash`；Markdown 缺少验收条件直接报错 | `contracts.py::validate_design_spec`、`design_spec_from_markdown` |
| 执行证据 | 返回的文件集合必须与任务 `outputs` 完全一致；路径安全；`.py` 通过 AST 语法解析；保存 `model-response.json`、`evidence.json`（files + sha256）；失败保存 `error.json` 与原始响应 | `agent_executor.py::execute_agent` |
| 验收 | 必须填写验收人与说明；CODE/TEST/DOC 任务必须存在 evidence，文件集合与 outputs 一致，且每个文件 SHA-256 匹配，否则拒绝验收（含篡改）；人工任务必须人工提交结果与说明 | `engine.py::accept`、`_verify_evidence` |
| 交接包 | manifest 结构校验；spec/plan 哈希可复核；artifacts 哈希逐个核对；`handoff.ready=true` 时每个任务必须 `done` 且有 `accepted_by`、产物与证据 | `contracts.py::build_handoff`、`handoff.py::inspect_handoff` |

诚实边界：执行 Agent 目前只做 **语法级** 检查并写入 `"behavior_verified": false`，不代表代码已实际运行通过。真实行为验证、独立测试与干净目录复验属于后续 delivery 层（见 `docs/06-plan-wbs.md` 的 T2.3–T3.3）。

## 5. 模块地图（`src/se_agent/orchestration/`）

| 模块 | 职责 | 关键对象/函数 |
|---|---|---|
| `plan.py` | 任务计划结构、依赖与覆盖校验 | `validate_plan`、`load_plan`、`PlanError` |
| `quality.py` | LangGraph 分解/审核/修订循环 | `quality_decompose`、`review_plan`、`metrics` |
| `agent.py` | 模型单次 JSON 调用适配器；读取 `.env` 与 `configured_model()`；保留原始响应 | `request_json`、`decompose`、`ModelRequestError` |
| `agent_executor.py` | 执行 Agent：读取依赖产物、生成文件、写证据；失败保留原始响应；重试带上次失败/退回原因 | `execute_agent` |
| `engine.py` | SQLite 任务状态机与事件记录 | `Orchestrator`、`TaskStatus`、`TaskRecord` |
| `contracts.py` | 规格导入（JSON/Markdown 适配）、计划契约映射、交接包导出 | `parse_design_spec`、`load_design_spec`、`build_handoff`、`plan_contract` |
| `handoff.py` | 交接包离线校验（迁自 assignment-3 的 `inspect_handoff`） | `inspect_handoff` |
| `cli.py` / `__main__.py` | 命令行入口与所有子命令 | `main` |
| `spec_ui.py` | Streamlit 规格导入、审核记录展示与人工批准页 | 直接 `streamlit run` |
| `dashboard.py` | 本地 HTTP 执行看板：任务表、动作表单、可选成果总览与依赖图 | `serve` |

## 6. 使用方式

以下命令默认已完成 `uv sync --group dev`（包以可编辑方式安装，可 `python -m se_agent.orchestration`）。未安装时用 `PYTHONPATH=src`。

### 6.1 规格导入（离线）

```bash
uv run python -m se_agent.orchestration import-spec \
  examples/specs/online-bookstore-srs-v0.1.md \
  --project-id bookstore --project-name 在线书店 --spec-id DS-BOOKSTORE-001 \
  --output data/bookstore-spec.json
```

`import-spec` 不调用模型：JSON 走契约校验；Markdown 仅接受带验收列/“验收：”的表格或列表，缺失即报错。

### 6.2 任务计划（需要模型）

```bash
uv run python -m se_agent.orchestration quality-decompose data/bookstore-spec.json \
  --output data/review-bundle.json --max-revisions 3 --threshold 90
uv run python -m se_agent.orchestration confirm-plan data/review-bundle.json \
  --reviewer "张三" --output data/approved-plan.json
```

- `quality-decompose` 返回 `status ∈ awaiting_confirmation | needs_manual`，历史保存在 `history[]`（每轮 plan、metrics、review）；
- `confirm-plan` 只接受 `awaiting_confirmation` 的计划并写入 `confirmed_by`；评分未达阈值但硬性检查通过的计划，需在规格审批页填写理由后人工批准；
- 单次 `decompose` 可跳过质量循环直接生成候选计划（不推荐用于正式流程）。

### 6.3 执行、验收与交接

```bash
uv run python -m se_agent.orchestration --plan data/approved-plan.json --db data/run.sqlite3 validate
uv run python -m se_agent.orchestration --plan data/approved-plan.json --db data/run.sqlite3 status
uv run python -m se_agent.orchestration --plan data/approved-plan.json --db data/run.sqlite3 agent-run T-001
uv run python -m se_agent.orchestration --plan data/approved-plan.json --db data/run.sqlite3 \
  accept T-001 --reviewer "张三" --evidence "已在本地打开页面并逐条核对验收条件"
uv run python -m se_agent.orchestration --plan data/approved-plan.json --db data/run.sqlite3 \
  export-handoff --spec data/bookstore-spec.json --out data/handoff
uv run python -m se_agent.orchestration verify-handoff data/handoff
```

- `start` 只迁移状态；`agent-run` 会调用模型。人工任务（`type=human`）用 `start` → `submit <task> "<说明>"` → `accept`；
- 其他状态操作：`reject --reviewer --reason`、`retry`、`pause --reason`、`resume --approver`；
- 每份计划应使用独立 `--db`；状态库改变计划后启用会直接报错；
- 模型相关命令需要项目根目录 `.env`（见 `.env.example`）；离线测试用 mock，不需要密钥。

### 6.4 规格与计划审批页（Streamlit）

```bash
uv run streamlit run src/se_agent/orchestration/spec_ui.py \
  --server.address 127.0.0.1 --server.port 8514
```

- 默认载入 `examples/specs/arithmetic-design.json`，可用 `SE_AGENT_SAMPLE_SPEC` 替换；也可上传需求层导出的 `DesignSpecification` JSON 或契约 0.1 JSON；
- 审批记录保存在 `SE_AGENT_DATA_DIR`（默认 `data/`）下的 `plan-approvals.sqlite3`，按审核记录哈希索引；
- 若示例目录旁存在 `arithmetic-review-bundle.json` / `arithmetic-approved-plan.json`，页面可载入历史记录；这些彩排文件不在仓库内；
- 批准后可下载 `development-plan.json` 并跳转到执行看板（`SE_AGENT_DASHBOARD_URL`，默认 `http://127.0.0.1:8510/`）。

### 6.5 执行看板（本地 HTTP）

```bash
uv run python -m se_agent.orchestration.dashboard \
  --plan data/approved-plan.json --db data/run.sqlite3 --port 8510 --show-summary
```

- 只绑定 `127.0.0.1`，校验 `Host`/`Origin` 防跨站表单提交；同一时间只允许一个任务执行；
- 启动时启用 `recover_running=True`，所以同一个状态库只启动一个看板；
- `--show-summary` 打开成果总览与可拖动的依赖图（拖动只改变图上的位置，不改变数据与依赖）。

### 自动试跑与恢复

使用带审批人的计划启动看板后，可点击「开始一键试跑」。试跑状态及产物位于
`<运行库>.trial.sqlite3` 及其 `.artifacts` 目录。每个非人工节点生成产物后，
平台核对文件清单和哈希，记录为「产物已校验」。组装后可进行[网页验证与自动返工](auto-trial.md)。
人工节点和需要其先完成的下游节点保留在等待状态。

失败后点「继续试跑」。平台先校验断点产物，再从失败节点继续。
发生文件变化时会显示对应任务和文件，并停止使用该断点。
不同计划应使用各自的运行库。正式验收和交接沿用原入口。

### 计划修订与预览

在规格审批页生成并审核候选计划后，可以上传上一版已批准计划进行对照。
页面显示新增、移除、直接修改、受需求变更影响的任务及下游待复验节点。
未受影响的节点仅列为复用候选，复用前仍需核对对应产物与证据。
核对预览后勾选确认，再填写审批人和理由。审批记录按规格、计划及预览内容绑定，
更换候选或基线后需要重新核对。下载仍使用现有的已批准计划与审批记录格式。

## 7. 持久化布局

```text
data/
├── approved-plan.json
├── run.sqlite3                     # task_state / task_events / plan_identity
└── run.sqlite3.artifacts/
    └── T-001/attempt-1/
        ├── model-response.json     # 模型解析后的输出
        ├── model-response.raw.txt  # 仅失败时保留原始响应（若有）
        ├── error.json              # 仅失败时
        ├── evidence.json           # task/attempt/files/sha256/checks/executor/behavior_verified
        └── <任务 outputs 声明的文件>
```

`task_events` 记录每次操作（`plan_loaded`、`started`、`result_submitted`、`accepted`、`rejected`、`paused`、`resumed`、`retry_requested` 等）及操作者/原因，交接包的 `execution.json` 会原样带出。

## 8. 已知限制与后续工作

1. **未迁入书店模板执行器**：原 `executor.py`、`assembly.py`、`templates/` 只服务“书店”固定任务 T-001~T-005，与通用编排无关，已剔除；执行统一走执行 Agent 或人工任务。
2. **行为验证缺口**：`agent_executor` 只做语法检查，`evidence.behavior_verified` 恒为 `false`；独立试跑将浏览器结果另存到 checks，不改变正式交接状态。
3. **两套计划模型并存**：`core/planning.py` 仍有旧冻结版 `DevelopmentPlan` / `Engineering`，编排层使用更轻量的计划 dict + SQLite 状态机；尚未合并，接入前以编排层为准（风险 R13）。
4. **模型调用未走 `ModelRunner`**：`orchestration/agent.py` 直接用 OpenAI SDK 读取 `.env`，不走 `core/models.py` 的预算、缓存与调用台账；属于迁入过渡期例外（ADR-0003），后续统一。
5. **契约版本**：`CONTRACT_VERSION = "0.1"`，manifest 的 `produced_by="homework2"`、`handoff.target="homework3"` 为兼容既有 JSON Schema 保留；改名为产品内阶段名需升版本并写 ADR。
6. **未验证项**：规格审批页与执行看板未做自动化浏览器测试（手工启动验证）；真实模型的分解/执行端到端未在本轮运行，只跑通了离线 mock 与 CLI 离线子命令。
7. **结构化并发**：调度器不自动批量并行执行任务；看板同一时间仅运行一个任务。

## B 线运行台账

参见[接入与失效规则](15-run-ledger.md)，包含新版审批、旧计划兼容和中断恢复。
