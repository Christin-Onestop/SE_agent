# 数据与接口契约

> 单一事实来源：`src/se_agent/core/schemas.py` 与 `src/se_agent/core/planning.py`。本文件解释约定与变更规则，字段定义以代码为准；两者冲突时以代码为准并立即修文档。

## 1. 黑板 `Blackboard`

一次运行的全部业务事实都保存在 `Blackboard`（字段 `extra="forbid"`，拒绝未声明字段）：

| 区域 | 字段（节选） | 说明 |
|---|---|---|
| 输入 | `idea`、`design_reference`、`frame`、`frame_hints` | 用户想法、可选参考规格、目标用户/目标/约束 |
| 探索 | `deliberation.problem`、`problem_views`、`exploration_dimensions`、`strategy_allocations`、`divergence_quality` | 问题定义、四角色观察、探索维度、策略分配、发散质量 |
| 候选 | `options`、`shortlist`、`claims`、`deliberation.option_history`、`semantic_relations` | `Option` 带版本号；历史版本不删除，状态改为 `superseded`/`merged` |
| 论证 | `critiques`、`objections`、`evidence`、`deliberation.events` | 评审意见、异议生命周期、事实材料、结构化发言事件 |
| 决策 | `decisions`、`deliberation.design_decisions`、`signoffs`、`proposal` | 人工/演示决策、设计决策、四角色签署、汇总方案 |
| 下游 | `engineering` | 规格与任务（当前需求层使用 `engineering.design: DesignSpecification`） |

### 1.1 关键对象与状态

- **Option**：`version` 从 1 递增；`status ∈ active | merged | superseded | rejected | conditional | selected`；修订产生新版本并保留旧版本，引用版本时写 `OPT-001@v2`。
- **Objection**：`kind ∈ factual | technical | requirement | value | resource | tradeoff`，`severity ∈ major | minor`；状态含 `open → proposed → awaiting_evidence / awaiting_review → resolved | retained | rejected | waived | escalated`，每次迁移写入 `transitions`（含操作者、理由、证据、版本）。
- **Evidence**：`judgment ∈ supported | refuted | inconclusive`；只有 `supported` 且与当前版本假设/异议绑定才被认可。
- **Signoff**：`verdict ∈ approve | accept_with_reservation | conditional | dissent | block | reject`；`conditional` 必须引用当前有效的条件编号；`block` 必须提供 `repair` 以及依据编号或设计原文摘录。
- **Decision.actor**：区分 `human`（真人）、`demo`（演示回答）、`agent`、`orchestrator`；不得把演示/模型决策伪装为人工确认。

### 1.2 编号约定

- 编号由 `next_id` / 各模块生成，常见前缀：`OPT`（候选）、`CLM`（论点）、`ASM`（假设）、`OBJ`（异议）、`EVD`（证据）、`DEC`（决策）、`DIM`（探索维度）、`PRB`（问题条目）、`VIEW`（角色视角）。
- 编号在同一黑板内唯一、只增不复用；带版本的引用统一写成 `<ID>@v<version>`。
- 新增编号类型时在 `docs/04-contracts.md` 登记，并保证 `next_id` 的序号计算把历史记录计入。

## 2. 下游交接：`DesignSpecification`

需求层的唯一对外契约是 `DesignSpecification`（`core/planning.py`）：

- `title`、`overview`
- `requirements: list[SpecRequirement]`（1–32 条）：`id`、`description`、`priority ∈ Must|Should|Could`、`acceptance`
- `modules: list[DesignModule]`（1–24 个）、`interfaces: list[DesignInterface]`（≤48）
- `constraints`（≤16）、`assumptions`（≤16）
- `decision_context`（可选）：选中方案、裁决、追溯编号快照

规则：
- 需求必须能追溯到来源（用户原话/证据/人工裁决/决策）；未决条件保留在 `assumptions`/`constraints` 中，不得伪造成已确认。
- `validate_spec` 必须通过；导出前由追踪校验（`verify_baseline_trace`）核对编号引用存在。
- 下游任务编排只读取该结构与 `decision_context`，不得反向修改需求层内部对象。

下游消费格式：`orchestration.contracts.parse_design_spec` 同时接受原生 `DesignSpecification` JSON（转换为 0.1 契约）与契约 0.1 JSON（见本文 §7、[12-handoff-contract.md](12-handoff-contract.md) 及仓库根 `contracts/` 下的 JSON Schema）。

## 3. 模型调用契约

- 统一入口：`core/models.py::ModelRunner.run(task, role, payload, schema, validate)`。
- 输出先按 Pydantic `schema` 校验，再执行 `validate` 回调；失败抛 `ModelError`/`ModelInvalidOutput`，不得吞错继续。
- 模型配置只从环境变量读取：`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL` 或 `MODEL_BASE_URL` + `MODEL_API_KEY` + `MODEL_NAME`；`RunConfig.mode="mock"` 时走 `core/mock.py`。
- 预算与用量由 `Store` 记录；`RunConfig` 控制 `max_calls`、`max_tokens`、`max_seconds` 与阶段预算。开始新阶段前确认预算尚有余量。

## 4. 持久化

- `core/storage.py::Store(path)` 使用 SQLite：保存运行记录、黑板版本快照、模型调用日志、预算预留与缓存、活动日志。
- 测试与验收必须使用临时目录；不要写入仓库 `data/`。
- 禁止把 `.env`、密钥或含原文的 `data/` 提交/上传。

## 5. 状态与证据约定（全项目通用）

| 状态 | 含义 |
|---|---|
| `passed` | 检查真实执行且满足断言（非空、有实际请求/断言） |
| `failed` | 检查执行且失败，附日志 |
| `skipped` | 明确跳过，必须写原因 |
| `not_run` | 未执行（缺少环境/未启用），不得计入通过 |
| `unverified` | 有产出但缺少可核对证据 |

规划中的节点/验收记录（M1–M3 落地，字段名可微调，语义不变；编排层已在交接包/证据中使用其中的哈希与状态语义，见 §7）：

```json
{
  "run_id": "run-...",
  "node": "acceptance.http",
  "attempt": 1,
  "status": "passed",
  "input_hash": "sha256:...",
  "output_hash": "sha256:...",
  "artifact_manifest_hash": "sha256:...",
  "model": "mock",
  "tokens": 0,
  "started_at": "...",
  "finished_at": "...",
  "evidence": "logs/..."
}
```

## 6. 契约变更政策

1. 仅允许向后兼容新增可选字段（带默认值）；删除/改名/改语义必须先升 schema 版本并写 ADR。
2. 修改 `schemas.py`/`planning.py` 的 PR 必须：说明影响面、更新本文件、补或改测试、检查所有引用点。
3. 下游消费方不得依赖 `Blackboard` 的内部字段顺序或未声明字段；Pydantic 已禁止额外字段。
4. 任何“通过”结论必须能指向对应证据与哈希；证据缺失时标记 `not_run`/`unverified`。

## 7. 任务编排层契约（`orchestration`）

> 实现：`src/se_agent/orchestration/plan.py`、`contracts.py`、`engine.py`、`agent_executor.py`、`handoff.py`；人类可读版见 [12-handoff-contract.md](12-handoff-contract.md)。

### 7.1 计划契约（`plan` dict）

```json
{
  "plan_id": "PLAN-...",
  "spec_id": "DS-...",
  "specification": "完整设计规格文本（执行 Agent 必填）",
  "requirement_ids": ["R-001", "R-002"],
  "tasks": [
    {
      "id": "T-001",
      "name": "任务名称",
      "type": "code | test | doc | research | human",
      "requirements": ["R-001"],
      "depends_on": [],
      "outputs": ["src/app.py"],
      "acceptance": ["可观察的验收条件"]
    }
  ]
}
```

校验规则（`validate_plan`，失败抛 `PlanError`）：

- `tasks`、`requirement_ids` 非空；需求编号非空且不重复；
- 任务 `id` 唯一；`name`、`type` 合法；`requirements`/`depends_on`/`outputs`/`acceptance` 均为数组且 `acceptance`、`outputs` 非空；
- 产物路径不得绝对路径、`..`、反斜杠、盘符或 `~`；每个产物只能属于一个任务；
- 引用需求必须已在 `requirement_ids` 中且全部需求被至少一个任务引用；依赖不得指向不存在任务或自身，且必须无环；
- 质量循环额外要求 `review_node` 中计划 `plan_id`/`spec_id`/需求集合与本轮基线一致；审核维度固定为 `coverage/granularity/description/acceptance/duplication`，总分 0–100 整数；阈值默认 90，修订次数 0–3。

计划契约映射（`plan_contract`）把任务转换为下游字段 `expected_artefacts`、`done_criteria`、`owner`（按 type 推断）并计算 `plan_hash = sha256(canonical(去掉 plan_hash 后的内容))`（带 `sha256:` 前缀）。

### 7.2 执行证据契约（`evidence.json`）

写入 `<db>.artifacts/<task_id>/attempt-<n>/evidence.json`：

```json
{
  "task": "T-001",
  "attempt": 1,
  "files": ["src/app.py"],
  "sha256": { "src/app.py": "<hex>" },
  "checks": ["syntax: src/app.py"],
  "executor": "model:deepseek-flash",
  "behavior_verified": false
}
```

- `files` 必须与任务 `outputs` 集合完全一致；`sha256` 必须覆盖全部 outputs；
- 失败时写 `error.json`，有原始响应时写 `model-response.raw.txt`；成功时写 `model-response.json`；
- `behavior_verified=false` 是诚实标记：本层只做文件集合/路径/`.py` 语法检查，不代表行为已验证；
- `engine.accept` 会重新读取 evidence 并逐文件重算 SHA-256：任何缺失、额外或变更的文件都拒绝验收。

### 7.3 状态库（SQLite）

| 表 | 字段 | 说明 |
|---|---|---|
| `task_state` | `task_id` PK, `status`, `attempts`, `result`, `history_json` | 任务当前状态与历史；`result` 存证据路径或失败/验收文本 |
| `task_events` | `event_id` 自增, `task_id`, `event`, `detail`, `created_at` | 追加式事件日志；交接包 `execution.json.events` 来源于此 |
| `plan_identity` | `signature` | 计划规范化 JSON 的 SHA-256；计划变化或旧库缺签名时拒绝沿用 |

状态迁移都在单个 `BEGIN IMMEDIATE` 事务内完成，并以 `WHERE task_id=? AND status=? AND attempts=?` 做 CAS；状态与事件同事务写入。`handoff.ready=true` 当且仅当所有任务 `done`。

### 7.4 交接包契约（`export-handoff` / `verify-handoff`）

见 [12-handoff-contract.md](12-handoff-contract.md)。校验入口 `handoff.inspect_handoff(directory)` 是离线的，不调用模型；返回 `{project, ready_for_acceptance, tasks, verified_artifacts}`，任何清单不一致、哈希不匹配或缺少人工验收记录都抛 `ContractError`。
