# 整合编排层（pipeline）

> 更新：2026-12-23。新建 `src/se_agent/pipeline/`，把需求生成（requirements）、任务编排（orchestration）、交付验收（delivery）三层串成一条端到端流水线。设计参考原仓库 `integration/service.py` 的断点续跑思路，并借鉴 Harnessless 的「证据链可回放、门禁不过不被口头总结覆盖」思想。

## 1. 定位与边界

分层架构（[03-architecture.md](03-architecture.md)）中，`requirements`、`orchestration`、`delivery` 三层各自是「零件齐全、可独立测试」，但缺少一个把三层串起来跑通的主引擎。`pipeline` 补上这一层：

- **显式阶段**：`requirements` → `orchestration` → `delivery`，各阶段通过桥接函数调用既有层能力，**不重复实现业务规则**。
- **诚实证据**：每步的输入、输出、命令、校验结论都以追加方式写入 `run-record.jsonl`，任何门禁不通过都不会被口头总结覆盖。
- **可回放**：支持从任意断点 `resume`，并重新核对证据一致性（`replay`）。
- **门禁**：每阶段结束由 `Gate` 判定能否进入下一阶段，失败即停并留痕。

不在本层范围：重新实现需求论证规则、任务状态机、清单/验收算法——这些仍归各自层负责；pipeline 只做**串联、门禁与证据**。

## 2. 端到端流程

```mermaid
flowchart LR
    A[spec / idea] --> S1[requirements<br/>载入并校验设计规格]
    S1 -->|gate: 规格有效| S2[orchestration<br/>分解并校验任务计划]
    S2 -->|gate: 计划有效| S3[delivery<br/>清单/冻结/验收/打包]
    S3 -->|gate: 验收通过| D[完成]
    S1 -.gate 不通过.-> X1[停，留痕]
    S2 -.gate 不通过.-> X2[停，留痕]
    S3 -.gate 不通过.-> X3[停，留痕]
```

每个阶段在证据链中留下 3 步记录：`start` → `run` → `gate`，共 9 步（3 阶段 × 3 步）。

## 3. 模块地图（`src/se_agent/pipeline/`）

| 模块 | 职责 | 关键对象/函数 |
|---|---|---|
| `record.py` | 证据链：JSONL 只追加写入、回放、摘要、篡改检测 | `RunRecord`、`RunStep`、`content_hash` |
| `gates.py` | 阶段定义、门禁判定、依赖校验与拓扑排序 | `Stage`、`StageGate`、`GateResult` |
| `stages.py` | 三阶段桥接：调用 requirements/orchestration/delivery 的能力 | `default_stages`、`requirements_run/gate` 等 |
| `requirements_engine.py` | 需求论证引擎：idea 经多角色论证收敛为设计规格 | `RequirementsEngine`、`RequirementsError` |
| `pipeline.py` | 调度主体：执行阶段、门禁、断点续跑 | `Pipeline`、`PipelineState` |
| `cli.py` | 命令行入口 | `run` / `resume` / `replay` |

## 3.1 需求论证引擎（从 idea 生成规格）

`RequirementsEngine` 把一句话想法经多角色论证收敛为 `DesignSpecification`，
复用 `requirements` 层的规则函数与 `core` 的 `Store` / `ModelRunner`，把原仓库
3000+ 行的状态机收敛为一条可离线验证的主线：

```mermaid
flowchart LR
    A[idea] --> B[frame<br/>框定目标/约束]
    B --> C[problem_explore<br/>四角色问题视角]
    C --> D[problem_definition]
    D --> E[diverge<br/>四角色发散候选]
    E --> F[cluster + synthesize<br/>去重合并]
    F --> G[shortlist + critique<br/>批判与异议]
    G --> H[respond + score<br/>回应与评分]
    H --> I[select + draft<br/>选择方案]
    I --> J[signoff<br/>多角色签署]
    J --> K[requirements_spec<br/>产出 DesignSpecification]
```

关键不变量：

- 模型调用在 `mode="mock"` 时由 `core/mock.py` 提供固定场景，可离线端到端跑通；
  真实模型只需配置 `DEEPSEEK_API_KEY`。
- 收敛判定由 `DeliberationController.evaluate` 完成；不达标时返回
  `ConvergenceResult` 并停在 `partial`，**不伪造「已收敛」**。
- 产出规格前必须通过 `scope_contract.validate_content` 校验；签核通过后把选中的
  设计决策标为 `approved`，供 `traceability` 溯源。

## 4. 证据链不变量

| 环节 | 不变量 | 实现 |
|---|---|---|
| 追加写入 | 证据只追加，绝不改写历史行 | `RunRecord._append_line` |
| 序号单调 | 每步 `seq` 递增，续跑从尾部恢复序号不重号 | `_next_seq` |
| 篡改检测 | 损坏行、序号回退都在 `verify()` 中报告，不静默覆盖 | `verify` |
| 门禁诚实 | 门禁不通过即抛 `PipelineError`，已写证据保留供定位 | `Pipeline._run_stage` |
| 断点续跑 | `resume` 只执行尚未 `ok` 的阶段，不重复执行已完成阶段 | `completed_stages` |
| 上下文恢复 | `resume` 自动从证据链恢复上次输入，可用新参数覆盖补缺 | `recorded_inputs` / `completed_results` |

## 5. 使用方式

```bash
# 端到端跑通（提供规格、计划、交付目录）
uv run se-agent-pipeline run \
  --spec examples/specs/campus-study-design.json \
  --plan tests/fixtures/todo-plan.json \
  --target examples/deliverables/campus-study

# 带验收包（跑冻结矩阵与验收）
uv run se-agent-pipeline run \
  --spec examples/specs/campus-study-design.json \
  --plan tests/fixtures/todo-plan.json \
  --target examples/deliverables/campus-study \
  --package data/package

# 断点续跑（自动恢复上次输入）
uv run se-agent-pipeline resume --run-id run-20261223-000000

# 上次缺计划失败 → 这次补 --plan 续跑
uv run se-agent-pipeline resume --run-id run-20261223-000000 --plan tests/fixtures/todo-plan.json

# 回放证据链并做一致性校验
uv run se-agent-pipeline replay --run-id run-20261223-000000
```

或编程调用：

```python
from se_agent.pipeline import Pipeline
from se_agent.pipeline.stages import default_stages

p = Pipeline("run-1", stages=default_stages(), data_dir="data")
state = p.run(spec_path="examples/specs/campus-study-design.json",
              plan_path="tests/fixtures/todo-plan.json",
              target_dir="examples/deliverables/campus-study")
assert state.finished
```

从一句话想法论证生成规格（`mode="mock"` 可离线跑通 requirements 阶段）：

```python
from se_agent.pipeline.requirements_engine import RequirementsEngine

engine = RequirementsEngine("data")
outcome = engine.run("做一个校园自习空间查询的网页工具")
spec = outcome["spec"]  # DesignSpecification
```

## 6. 已知限制与后续工作

1. **论证循环为最小主线**：`RequirementsEngine` 复用了 `requirements` 层核心函数，实现了 idea → 规格的完整主线，并已接入 `decision_policy` 决策策略（`RunConfig.decision_policy=True` 时，`select` 阶段走 `preflight` 严判 + `adjudicate` 裁决收口）；尚未接入原仓库的 funnel 漏斗收敛、`trade_study` 评分反馈、`assumption_review` 假设复核等机制；这些可在真实模型下按需补全。
2. **编排阶段默认走已有计划**：`orchestration` 阶段优先载入 `plan`/`plan_path`，仅在无计划时调 `quality_decompose`（走 `orchestration/agent.py` 直接读密钥，不走 `ModelRunner` 的 mock）；模型分解端到端未在本轮跑通，只验证了离线计划校验。
3. **未做整合界面**：暂未做对应原仓库 `app.py` 的顶层 Streamlit 整合界面，各阶段仍走各自入口（`spec_ui.py`、`dashboard.py`、`delivery/cli.py`）。
4. **证据链为文件级**：`run-record.jsonl` 记录的是步骤级摘要，未纳入 `core/storage.py` 的 SQLite 运行底座；后续可考虑统一到 `Store` 的活动记录，避免两套持久化。

## 7. 与原仓库 integration 的对应关系

| 原仓库 `integration/` | 本仓库去向 | 说明 |
|---|---|---|
| `service.py`（746 行编排器） | `pipeline/pipeline.py` | 自建轻量 Pipeline 替代，去掉 langgraph 状态机依赖 |
| `workflow.py`（2455 行 LangGraph 状态机） | 未迁入（ADR-0004 取舍） | 节点逻辑由三层的既有函数承载，pipeline 只做串联 |
| `app.py`（1058 行整合界面） | 未迁入 | 见「已知限制 3」 |
| `models.py`/`planning.py`/`schemas.py`/`storage.py` 等共享底座 | `core/` | 已迁入（见 [10-migration.md](10-migration.md)） |
