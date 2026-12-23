# 架构设计

> 更新：2026-12-17。实现变化时同步更新本文件与 `docs/04-contracts.md`。

## 1. 设计原则

1. **黑板是单一业务事实来源**：候选、论点、异议、证据、决策、签署都写入 `Blackboard`，模型只提议，程序负责校验与落账。
2. **规则与模型分离**：纯规则写成函数（如聚类、校验、收敛、排名）；模型调用统一走 `ModelRunner`，输出经 Pydantic schema 与 validate 回调双重校验。
3. **分层单向依赖**：`requirements` 依赖 `core`，`core` 不依赖 `requirements`；UI 只调用下层公开函数。
4. **证据先于结论**：没有通过校验的输出不进入黑板；没有证据的结论不标记为已解决或通过。
5. **fail-closed 与诚实状态**：校验失败、缺失或跳过不能被记为成功。
6. **可离线测试**：mock 模型提供稳定回复；测试不访问真实 API。

## 2. 分层

```mermaid
flowchart TD
    RU["requirements/discussion_ui.py\nStreamlit 论证面板"] --> RULES["requirements/*\n论证 · 协商 · 收敛 · 追踪"]
    RULES --> CORE["core/*\nschemas · planning · models · prompts\nmock · storage · presentation · human · budgets"]
    RULES --> REPORT["requirements/reporting.py\n需求规格导出"]
    REPORT --> CORE
    RULES -. "DesignSpecification" .-> ORCH
    OUI["orchestration/spec_ui.py · dashboard.py\n规格审批页 · 执行看板"] --> ORCH["orchestration/*\n计划校验 · 质量循环 · 状态机 · 合约"]
    OCLI["orchestration/cli.py\n命令行"] --> ORCH
    ORCH --> CORE
    ORCH --> LLM["OpenAI 兼容接口 / 离线 mock"]
    ORCH --> DB[("SQLite: 状态库 / 审批记录")]
    ORCH -. "规格 / 计划 / 交接包 JSON" .-> DELIVERY["delivery/*\n清单 · 冻结测试 · 独立验收 · RTM\n干净目录复验 · 篡改拦截"]
    DCLI["delivery/cli.py\n命令行"] --> DELIVERY
    CORE --> LLM
    CORE --> DB2[("SQLite: runs / calls / cache")]
```

> `core/` 中的 `planning.py`、`storage.py`、`prompts.py` 来自原集成层的共享内核；`orchestration/` 的 `agent.py` 直接调用 OpenAI SDK 属于迁移过渡期例外（见 [ADR-0003](adr/0003-adopt-assignment2-orchestrator.md)）。

## 3. 模块地图

### 3.1 `src/se_agent/core/`（共享内核）

| 模块 | 职责 | 关键对象/函数 |
|---|---|---|
| `schemas.py` | 全部 Pydantic 数据结构与黑板 | `Blackboard`、`Deliberation`、`Option`、`Objection`、`Evidence`、`Decision`、`RunConfig`、`digest` |
| `planning.py` | 规格与任务数据模型、基础校验与排期工具 | `DesignSpecification`、`SpecRequirement`、`validate_spec`、`fingerprint` |
| `models.py` | 统一模型调用：重试、预算、缓存、usage 记录、mock 切换 | `ModelRunner`、`configured_model`、`ModelError`、`ModelInvalidOutput` |
| `prompts.py` | 各任务与角色的提示词模板 | `TASKS`、`ROLES` |
| `mock.py` | 离线 mock 回复，保证测试确定 | `mock_reply`、`mock_problem`、`mock_semantic` |
| `storage.py` | SQLite 运行存储、调用日志、预算预留与缓存 | `Store`、`BudgetLimit`、`Cancelled` |
| `presentation.py` | 中文展示映射（角色、状态、维度） | `STAGES`、`STATUS`、`zh` |
| `human.py` | 人工确认/审批问答的校验 | `validate_answer` |
| `budgets.py` | 阶段预算定义 | `PHASE_LABELS`、`TASK_PHASE` |
| `ui_theme.py` / `ui_palettes.py` | Streamlit 主题与配色 | `render_*`、主题 CSS |
| `benchmark_fixtures.py` | mock 规格回复夹具 | `spec_reply` |

### 3.2 `src/se_agent/requirements/`（需求生成层）

| 模块 | 职责 |
|---|---|
| `exploration.py` | 问题探索：角色观察、问题定义、探索维度与质量、候选校验 |
| `strategies.py` | 探索策略与维度重点分配 |
| `phases.py` | 阶段函数：问题探索/定义、综合、补充发散、可行性、回应、修订准备、复核 |
| `semantic.py` | 候选语义关系（重复/互补/冲突）与合并 |
| `options.py` | 候选融合与硬约束可行性检查 |
| `deliberation.py` | 聚类、批判校验、异议记录、评分/共识/排名/敏感性、Proposal 与签署校验 |
| `negotiation.py` | 定向协商：回应、修订设计、独立复核、异议状态更新 |
| `convergence.py` | 收敛判定、候选进度、签署阻塞、`DeliberationController` |
| `decision_policy.py` | 异议分级、去重、裁决、硬性发现复核 |
| `argumentation.py` | 论点事件、异议状态迁移留痕 |
| `scope_contract.py` | 范围与排除项校验、裁决条款一致性 |
| `revisions.py` | 用户反馈影响评估与版本更新 |
| `traceability.py` | 需求来源、决策快照、基线追踪校验 |
| `trade_study.py` | 重评与评分分歧研究 |
| `chat.py` | 自然语言回复解析（框定信息、选项、证据格式） |
| `reporting.py` | 需求规格导出与报告 |
| `discussion_ui.py` | 设计论证 Streamlit 面板 |

### 3.3 `src/se_agent/orchestration/`（任务编排层，迁自 assignment-2）

| 模块 | 职责 |
|---|---|
| `plan.py` | 任务计划结构校验：任务类型、需求引用与覆盖、产物路径安全、产物唯一负责人、依赖无环 |
| `quality.py` | LangGraph 状态图：分解 → 审核（五维评分 + findings）↔ 修订；返回 `awaiting_confirmation` / `needs_manual` |
| `agent.py` | 单次 JSON 模型调用适配器；读取 `.env` 与 `core.models.configured_model()`；保留原始响应 |
| `agent_executor.py` | 执行 Agent：读取传递依赖产物、按任务卡生成文件、写 `evidence.json`，失败保留错误与原始响应 |
| `engine.py` | SQLite 任务状态机：`blocked/ready/running/awaiting_acceptance/done/failed/paused`；事务 + CAS；重启恢复 |
| `contracts.py` | 设计规格 0.1 契约校验、Markdown 适配、原生 `DesignSpecification` 兼容、计划契约映射、交接包导出 |
| `handoff.py` | 交接包离线校验（清单、规格/计划哈希、产物哈希、人工验收记录） |
| `cli.py` / `__main__.py` | 命令行入口：规格导入、计划生成/确认、执行、验收、交接包导出与校验 |
| `spec_ui.py` | Streamlit 规格输入与计划审批页 |
| `dashboard.py` | 本地 HTTP 执行看板：任务表、操作表单、可选成果总览与可拖动依赖图 |

编排层内部依赖：`quality → agent`；`agent_executor → agent`；`contracts → engine`；`handoff → contracts`；`cli` 组合以上模块；`spec_ui` 只依赖 `agent/contracts/plan/quality`；`dashboard` 只依赖 `engine/plan/agent_executor`。详细流程与不变量见 [11-orchestration.md](11-orchestration.md)。

### 3.4 交付层 `src/se_agent/delivery/`（M2–M3，已实现）

| 模块 | 职责 | 关键对象/函数 | 状态 |
|---|---|---|---|
| `manifest.py` | 交付物清单：逐文件 SHA-256 + 根哈希，写出/校验 `manifest.json` | `build_manifest`、`verify_manifest`、`root_hash`、`compute_files`、`ManifestError` | 已实现（T2.3，C） |
| `coder.py` | 工具循环编码：读代码 → 补丁 → 跑测试 → 校验；模型函数可注入 | `tool_loop`、`apply_patch`、`run_test`、`CoderError` | 已实现（T5.1，C） |
| `package.py` | 导出包骨架：用清单固化交付物、目录/ZIP 打包、解压复验 | `package_directory`、`package_zip`、`extract_and_verify`、`PackageError` | 已实现（T3.1，C 线骨架） |
| `common.py` / `spec.py` | 规范化 JSON 哈希/路径工具；规格规范化（原生或契约 0.1）与 `spec.md` 渲染 | `content_hash`、`safe_relative`、`normalize_spec`、`read_spec`、`SpecError` | 已实现（D） |
| `test_matrix.py` | 冻结测试矩阵：用例校验、`matrix_hash`、`test.md`、按规格生成用例草稿 | `build_test_matrix`、`load_test_matrix`、`generate_cases`、`render_test_markdown` | 已实现（T2.4/T2.6，D） |
| `change_package.py` | 冻结变更包（规格 + 矩阵 + 独立验收测试）与重新审批 | `create_package`、`load_package`、`reapprove_package`、`ChangePackageError` | 已实现（FR-27，D） |
| `acceptance.py` | 隔离副本执行 command/http/manual 用例并记录证据 | `run_acceptance`、`judge_command_output`、`AcceptanceError` | 已实现（T2.4，D） |
| `rtm.py` | 需求 → 模块 → 任务 → 测试 → 证据矩阵与 P0 缺口 | `build_rtm`、`render_rtm_markdown`、`RTMError` | 已实现（T2.5，D） |
| `verify.py` | 确定性 zip、干净目录复验、篡改差异与验收记录比对 | `export_package`、`verify_package`、`VerificationError` | 已实现（T3.2/T3.3，D） |
| `report.py` | 交付证据报告：汇总冻结包/验收/RTM/复验为自包含 HTML（T4.1 降级） | `collect_report`、`render_evidence_html`、`write_report_html` | 已实现（D） |
| `ledger.py` | 统一运行台账可选桥接：验收/复验结论 → `Workflow.record_check` 参数 | `acceptance_check_args`、`verification_check_args`、`record_checks`、`LedgerError` | 已实现（T3.4 下游侧，D；真实登记与版本保护已验证） |
| `cli.py` / `__main__.py` | 命令行入口 `python -m se_agent.delivery` | `main` | 已实现（D） |

依赖方向：`delivery` 只依赖标准库与同层模块，**不导入** `orchestration`、`requirements`、
`core`；作为上游契约的下游消费者，只读契约 JSON 与文件系统，不改编排层内部状态。
唯一例外是 `ledger.py` 这个**可选桥接层**：只在 `record_checks` 显式调用且未注入 `flow` 时
惰性导入 `Workflow`，接口未就绪即抛错、绝不静默跳过；核心交付模块均不经过它。
`package.py`（C 线导出包骨架）与 `verify.py`（D 线完整复验）都用 `manifest.json` 作为
比对基准：前者打包与解压复验，后者额外校验冻结文件、重跑验收并与原记录比对。
不变量与验收规则见 [14-delivery.md](14-delivery.md)。

当前包结构：

```text
src/se_agent/
├── core/            共享内核（已有）
├── requirements/    需求生成（已有）
├── orchestration/   任务编排（已有：计划校验、状态机、执行证据、交接契约）
├── delivery/        交付清单、代码生成、导出包、测试冻结、独立验收、RTM、干净目录复验（已实现）
└── ui/              M2：统一工作台入口（当前保留 requirements/discussion_ui 与 orchestration/spec_ui、dashboard）
```

## 4. 需求生成主流程

1. 输入想法，抽取/确认 `Frame`（目标用户、目标、约束）。
2. 四角色问题探索 → 产品经理汇总问题定义 → 问题门禁。
3. 四角色独立发散（策略 + 维度重点）→ 聚类 → 语义比较 → 融合互补 → 可行性检查 → 发散质量门禁/补充发散。
4. 短名单 → 四角色交叉批判 → 异议路由（事实/价值/技术）→ 回应与修订 → 独立复核 → 收敛检查。
5. 四角色评分 → 共识与排名 → 人工选择/确认 → 起草 Proposal → 四角色签署 → 需求规格与来源追踪。
6. 人工确认后的 `DesignSpecification` 作为下游任务编排的唯一输入契约。

详细状态与字段见 [docs/04-contracts.md](04-contracts.md)；流程图在 `docs/adr/` 中随决策更新。

## 4.1 任务编排主流程

1. `import-spec`：把 JSON 契约或 Markdown 规格规范化为 0.1 契约并计算 `content_hash`；缺失验收条件直接失败。
2. `quality-decompose`：LangGraph 调度分解 → 审核 ↔ 修订；审核给出五维评分与 findings，满足阈值且无覆盖缺口则进入 `awaiting_confirmation`，修订次数用尽为 `needs_manual`。
3. 人工批准：`confirm-plan`（只接受已达门槛的候选计划）或 Streamlit 审批页；批准人写入 `confirmed_by`。
4. `Orchestrator` 加载计划并绑定计划签名到 SQLite；依赖满足的任务进入 `ready`。
5. `agent-run`：执行 Agent 生成输出文件、保存原始响应与 `evidence.json`（files + sha256）；任务进入 `awaiting_acceptance`。
6. `accept`：人工填写说明并核对证据文件集合与 SHA-256；通过后 `done` 并解锁下游，退回/重试走 `failed`。
7. `export-handoff`：导出 `manifest.json`、`spec.json`、`plan.json`、`execution.json`、`artifacts/`；`verify-handoff` 离线复核哈希与验收记录。

证据链的诚实边界：执行 Agent 只做语法检查并标注 `behavior_verified=false`；真实运行验证由交付层承担——冻结测试矩阵、独立验收（命令 / HTTP / 人工项）、RTM 与干净目录复验见 [14-delivery.md](14-delivery.md)。

## 5. 依赖规则（评审必查）

- `core` 不得导入 `requirements`、`orchestration`；`requirements` 可导入 `core`；`orchestration` 可导入 `core`。
- `requirements` 与 `orchestration` 之间不直接 import；交接通过 `DesignSpecification`（或契约 0.1 JSON 文件/数据）完成。
- `orchestration` 内部保持单向：`contracts → engine`、`handoff → contracts`、`agent_executor/quality → agent`；禁止反向导入。
- `delivery` 只读契约 JSON/文件，仅依赖标准库与同层模块；禁止导入 `orchestration`/`requirements`/`core`，也不得修改上游状态库。
- 模型输出校验失败必须抛出 `ValueError` 或返回失败状态，禁止静默修正后继续。
- 新增跨层依赖需要在 PR 中说明并更新本文件；循环依赖直接阻塞合并。
- 测试可导入任意层，但不得访问网络或真实模型。

## 6. 扩展点（为后续阶段预留）

- `Requirement` 输出 `DesignSpecification`：下一层只需消费该结构，不直接读 `Blackboard` 内部字段；`orchestration.contracts.parse_design_spec` 已可直接接收该 JSON。
- 运行台账：需求层 `core/storage.py::Store` 保存运行、黑板版本与调用日志；编排层目前使用独立的每计划 SQLite 状态库，M1/M3 统一台账字段（见 `docs/04-contracts.md` §5、§7）。
- 验收与复验：`delivery/verify.py` 在干净临时目录解压交付包、核对清单与冻结文件、按冻结矩阵重跑验收并与原验收记录比对；`delivery/acceptance.py` 负责独立验收，`delivery/rtm.py` 负责需求追踪矩阵（均已实现，见 [14-delivery.md](14-delivery.md)）。`orchestration.handoff.inspect_handoff` 仍提供交接包层面的哈希与验收校验。
- 计划模型统一：`core/planning.py` 的旧 `DevelopmentPlan` 与编排层计划 dict 尚未合并；新代码以编排层为准，合并前不要同时扩展两套。
