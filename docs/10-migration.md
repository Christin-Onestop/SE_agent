# 迁移说明（assignment1 + assignment2 → SE_agent）

> 日期：2026-12-17。本文件记录两轮迁移：哪些内容被迁入、路径与导入如何映射、做了哪些改造、哪些内容有意未迁，以及后续待办。

## 1. 来源与去向

- 第一轮：`D:/assignment_2026.9-2027.1/SE/SE-Agents/assignment-1/assignment1/`（需求生成层）及其依赖的 `SE-Agents/integration/` 共享模块、`SE-Agents/tests/` 中的纯规则测试 → `src/se_agent/requirements/`、`src/se_agent/core/`。
- 第二轮（2026-12-17 追加）：`SE-Agents/assignment-2/` 的 `src/orchestrator/`、`tests/`、`specs/`、`contracts/`，以及 `assignment-3/assignment3/handoff.py` 的离线校验逻辑 → `src/se_agent/orchestration/`、`tests/`、`examples/specs/`、`contracts/`。
- 去向：`D:/assignment_2026.9-2027.1/SE/SE_agent/`（本目录；此前曾位于 `SE-Agents/SE_agent/`，已整体移至 `SE/SE_agent/`）。
- 旧目录 `assignment-1/`、`assignment-2/`、`assignment-3/`、`integration/` 保持原样未删除；不再作为主开发目录。

## 2. 第一轮映射（assignment1 → requirements/core）

| 原位置 | 新位置 | 说明 |
|---|---|---|
| `assignment-1/assignment1/*.py`（除 `benchmark.py`） | `src/se_agent/requirements/` | 需求生成 16 个模块 + `reporting.py` |
| `integration/reporting.py` | `src/se_agent/requirements/reporting.py` | 归入需求层，避免 `core → requirements` 反向依赖 |
| `integration/schemas.py` 等共享内核 | `src/se_agent/core/` | 见 §2.1 |
| `tests/test_review_provenance.py`、`tests/test_semantic_integrity.py` | `tests/` | 改写导入；夹具改为 `tests/requirement_helpers.py` |
| `assignment-1/assignment1/benchmark.py` | 未迁入 | 依赖旧 `Service` 与构建链路，见 §5 |
| `assignment-1/README.md`、根 `README.md` 等 | 不照搬 | 内容已被新文档体系覆盖 |

### 2.1 迁入的共享内核（`src/se_agent/core/`）

`schemas.py`、`planning.py`、`models.py`、`prompts.py`、`mock.py`、`benchmark_fixtures.py`、`storage.py`、`presentation.py`、`human.py`、`budgets.py`、`ui_theme.py`、`ui_palettes.py`。

只保留需求层与编排层实际需要的模块；`windows_io.py`、`task_execution.py`、`service.py`、`workflow.py`、`app.py`、`cli.py`、`engineering_ui.py` 等未迁入。

## 3. 第二轮映射（assignment2 → orchestration）

### 3.1 代码

| 原位置（`assignment-2/` 或 `assignment-3/`） | 新位置（`src/se_agent/orchestration/`） | 改造内容 |
|---|---|---|
| `src/orchestrator/plan.py` | `plan.py` | 仅改模块说明；逻辑不变 |
| `src/orchestrator/engine.py` | `engine.py` | 仅改模块说明；SQLite 状态机与 CAS 逻辑不变 |
| `src/orchestrator/quality.py` | `quality.py` | 仅改模块说明；LangGraph 分解/审核/修订逻辑不变 |
| `src/orchestrator/agent.py` | `agent.py` | 导入改为 `se_agent.core.models.configured_model`；`.env` 根目录定位保持 `parents[3]`（新路径深度一致） |
| `src/orchestrator/agent_executor.py` | `agent_executor.py` | 导入改为 `se_agent.core.models`；证据中的 `executor` 从硬编码 `deepseek` 改为如实记录 `model:<配置模型名>` |
| `src/orchestrator/contracts.py` | `contracts.py` | 导入改为 `se_agent.core.planning`；文档链接更新；契约常量保持 0.1 兼容 |
| `src/orchestrator/cli.py` | `cli.py` | 删除 `run`、`assemble` 子命令；程序名改为 `se-agent-orchestration`；默认 `--plan` 改为 `data/task-plan.json`；新增 `verify-handoff` |
| `src/orchestrator/spec_web.py` | `spec_ui.py` | 改为 `se_agent.orchestration.*` 导入；标题改为 `SE_agent`；示例路径改为 `examples/specs/`；环境变量改为 `SE_AGENT_SAMPLE_SPEC`、`SE_AGENT_DATA_DIR`、`SE_AGENT_DASHBOARD_URL`；审批库改为 `plan-approvals.sqlite3` |
| `src/orchestrator/dashboard.py` | `dashboard.py` | 删除 `execute` 与 `run` 分支；标题改为 `SE_agent`；移除硬编码的 `plan-todo-web-001` 中文标签，改用任务名与验收条件；`--plan` 改为必填 |
| `assignment-3/assignment3/handoff.py` | `handoff.py` | 吸收为交接包离线校验；导入改为 `.contracts`（不再依赖 assignment-3） |

### 3.2 样例、契约与测试

| 原位置 | 新位置 | 说明 |
|---|---|---|
| `assignment-2/specs/arithmetic-design.json`、`online-bookstore-srs-v0.1.md`、`todo-example.md` | `examples/specs/` | 原样复制，作为示例输入 |
| `assignment-2/contracts/*.schema.json` | `contracts/` | 原样复制；新增 `contracts/README.md` 改写路径 |
| `assignment-2/tests/fixtures/todo-plan.json` | `tests/fixtures/todo-plan.json` | 原样复制，作为计划/契约/执行测试夹具 |
| `assignment-2/tests/test_plan.py` | `tests/test_orchestration_plan.py` | 改写导入；移除对未迁入的 `task-plan-v0.1.yaml`（书店计划）的断言，新增“需求未覆盖/依赖循环”反例 |
| `assignment-2/tests/test_engine.py` | `tests/test_orchestration_engine.py` | 改写导入；移除依赖书店模板执行器的用例；改为内联两任务计划（T-002 依赖 T-001） |
| `assignment-2/tests/test_agent_executor.py` | `tests/test_orchestration_agent_executor.py` | 改写导入；去掉对书店 YAML 计划的依赖，改用无 `specification` 的 todo 计划副本验证拒绝路径 |
| `assignment-2/tests/test_contracts.py` | `tests/test_orchestration_contracts.py` | 改写导入：`assignment3.handoff.inspect_handoff` → `se_agent.orchestration.handoff.inspect_handoff`；`integration.planning` → `se_agent.core.planning`；规格路径改为 `examples/specs/` |

### 3.3 导入映射

| 旧导入 | 新导入 |
|---|---|
| `from assignment1.X import ...` | `from se_agent.requirements.X import ...` |
| `from integration.schemas import ...` 等 | `from se_agent.core.schemas import ...` |
| `from integration.planning import DesignSpecification, validate_spec` | `from se_agent.core.planning import DesignSpecification, validate_spec` |
| `from integration.models import configured_model` | `from se_agent.core.models import configured_model` |
| `from orchestrator.X import ...` / `from orchestrator import ...` | `from se_agent.orchestration.X import ...` / `from se_agent.orchestration import ...` |
| `from assignment3.handoff import inspect_handoff` | `from se_agent.orchestration.handoff import inspect_handoff` |

迁移后检查无残留旧路径：

```bash
grep -rn "from integration\|from assignment1\|from assignment2\|from assignment3\|from orchestrator\|import orchestrator" src tests   # 应为空
```

### 3.4 有意未迁入（assignment-2）

| 内容 | 原因 | 后续 |
|---|---|---|
| `src/orchestrator/executor.py`（书店本地模板执行器） | 只识别固定任务号 T-001~T-005 与固定书店文件，属于演示 fallback；不能支撑通用项目 | 执行路径保留执行 Agent 与人工任务；若需离线样例，改为按任务计划声明生成/校验的证据型夹具 |
| `src/orchestrator/assembly.py`（组装书店源文件） | 同样绑定 `BOOKSTORE_OUTPUTS`，与通用交付无关 | 在 delivery 层实现通用交付目录组装与清单哈希 |
| `src/orchestrator/templates/`（书店 5 个源码模板） | 仅为上述模板执行器服务 | 不迁入 |
| `task-plan-v0.1.yaml`（书店 11 需求 8 任务计划） | 绑定书店案例的旧计划，且依赖未迁入的模板执行器与旧编排演示 | 需要书店案例时由新流程重新 `quality-decompose` 生成 |
| `docs/修改计划-20261203.md`、`docs/worklog/`、`docs/非黑盒流程改造.md` 等过程文档 | 属于历史修改计划与工作日志，不是当前系统事实来源 | 要点已吸收到 `docs/06-plan-wbs.md`、`docs/09-risk-decisions.md` 与本文件 |
| 彩排生成的审核包/批准计划/数据库/artifacts | 原仓库未包含或含运行产物 | 用新流程重新生成并写入本地 `data/` |

### 3.5 与新项目文档的对应

- 作业二 README 中的“规格与审批 / 执行看板 / 命令行”说明已改写进 [11-orchestration.md](11-orchestration.md) 与 [12-handoff-contract.md](12-handoff-contract.md)。
- 作业二的 SRS、流程图要点已吸收到 `docs/02-requirements.md`（FR-13~FR-19）、`docs/03-architecture.md`（§3.3、§4.1）与 [11-orchestration.md](11-orchestration.md)（§2、§3）。

## 4. 第一轮遗留（仍有效）

| 内容 | 状态 |
|---|---|
| `assignment-1/assignment1/benchmark.py` | 未迁入；依赖旧 `Service` 与构建链路，待新编排/台账稳定后重建到 `benchmarks/` |
| 旧 `integration.service/workflow/app/cli` | 未迁入，不再维护 |
| 依赖 `Service` 的旧测试 | 未迁入；当前测试由需求层纯规则测试 + 编排层测试组成 |

## 5. 迁移后验证（已执行，2026-12-17）

在 `D:/assignment_2026.9-2027.1/SE/SE_agent/` 下，使用 `SE-Agents/.venv` 的 Python 3.11 环境执行：

```bash
ruff check .                 # All checks passed!
pytest -q                    # 42 passed（7 个测试文件，约 6 秒）
```

- 43 个包/模块全部可 `importlib.import_module`，0 错误（导入 Streamlit 页面模块会输出无上下文的警告，不影响结果）。
- 离线 CLI 验证通过：
  - `python -m se_agent.orchestration import-spec examples/specs/online-bookstore-srs-v0.1.md ...` 输出 11 条需求与 `content_hash`；
  - `python -m se_agent.orchestration --plan tests/fixtures/todo-plan.json validate` 输出“计划通过结构校验”。
- 未调用任何真实模型或外部网络；未启动 Streamlit/看板做浏览器手工验证；未用真实模型跑 `quality-decompose` / `agent-run` 端到端。

## 6. 遗留 TODO

1. 生成并提交 `SE_agent/uv.lock`；验证 `uv sync --group dev` 在新机器上可用（当前新增 `langgraph`、`pyyaml` 依赖，CI 仍用 `uv sync --group dev`）。
2. 统一 `core/planning.py` 旧 `DevelopmentPlan` 与编排层计划模型（风险 R13）。
3. 将 `orchestration/agent.py` 的单次 JSON 调用收敛到 `core/models.py::ModelRunner`，补 token/调用台账（风险 R14、ADR-0003）。
4. 把编排层状态库与需求层 `Store` 运行台账打通，记录节点/哈希/模型/用量（FR-21/T1.3）。
5. 交付层（`delivery/`）：整体交付清单哈希、独立验收与测试冻结、RTM、干净目录复验与篡改拦截（T2.3–T3.3）。
6. 用真实模型完整跑一次“四则运算”或“待办”案例，记录调用次数、耗时、交付哈希与 `verify-handoff` 输出；补一次手工浏览器演示记录。
7. 清理 `core/prompts.py`、`core/planning.py` 中需求层不用的旧全局工作流模型（不要破坏 `schemas` 引用）。
8. 将 `requirements/discussion_ui.py` 与 `orchestration/spec_ui.py` 串到统一入口（M4），并决定是否把 `requirements/reporting.py` 导出升级为同时输出契约 0.1 JSON。
