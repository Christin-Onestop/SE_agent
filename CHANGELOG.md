# 变更记录

本文档记录对项目结构、契约和功能的可见变更。格式参考 Keep a Changelog，版本号遵循语义化版本。

## [Unreleased]

- B 线新增版本化审批台账、编排入口、下游失效和恢复测试。[接入说明](docs/14-run-ledger.md)

- 作业二增加任务复验讨论、修订版试跑、网页自动检查和有限返工。[配置与测试记录](docs/auto-trial.md)

### Added

- 已批准计划支持独立试跑与失败恢复，保留已校验的产物，试跑结果和人工验收分开记录。

- 编排审批页新增计划版本对照、下游复验范围和基于规格、计划与预览内容的审批绑定。

- 新增任务编排层 `src/se_agent/orchestration/`（迁自 `assignment-2` 并改写导入）：计划校验 `plan.py`、LangGraph 质量循环 `quality.py`、模型适配 `agent.py`、执行 Agent 证据 `agent_executor.py`、SQLite 任务状态机 `engine.py`、规格/交接契约 `contracts.py`、交接包离线校验 `handoff.py`、命令行 `cli.py`、规格审批页 `spec_ui.py`、执行看板 `dashboard.py`。
- 新增 CLI 子命令 `verify-handoff`（离线校验交接包）与入口 `se-agent-orchestration`。
- 新增 `contracts/`：`design_spec.schema.json`、`orchestration_handoff.schema.json` 与说明。
- 新增示例规格 `examples/specs/`（四则运算、在线书店 SRS、待办示例）与测试夹具 `tests/fixtures/todo-plan.json`。
- 新增文档 `docs/11-orchestration.md`、`docs/12-handoff-contract.md`、`docs/adr/0003-adopt-assignment2-orchestrator.md`。
- 新增依赖 `langgraph>=1,<2`、`pyyaml>=6,<7`（原作业二已使用）。

### Changed

- 编排层文案/环境变量改为 `SE_agent` 命名（`SE_AGENT_SAMPLE_SPEC`、`SE_AGENT_DATA_DIR`、`SE_AGENT_DASHBOARD_URL`）；审批库改为 `data/plan-approvals.sqlite3`。
- 看板 `--plan` 改为必填；移除硬编码的 todo 案例标签，改用计划中的任务名与验收条件；证据中的 `executor` 改为如实记录配置模型名。
- 同步更新 README、架构、需求、契约、计划、测试、规范、风险与迁移文档。
- 离线测试从 11 项增至 42 项。

### Removed

- 未迁入作业二仅服务书店案例的本地模板执行器 `executor.py`、组装 `assembly.py`、`templates/`，以及 CLI `run`/`assemble` 与看板 `run` 分支。

## [0.1.0] - 2026-12-17

### Added

- 建立标准 `src` 布局的 `SE_agent` 项目：`src/se_agent/core/` 与 `src/se_agent/requirements/`。
- 迁入原 `assignment-1/assignment1` 的需求生成模块（论证、协商、收敛、决策、追踪与讨论面板），并统一改写导入路径。
- 迁入需求层依赖的共享内核模块（`schemas`、`planning`、`models`、`prompts`、`mock`、`storage`、`presentation`、`human`、`budgets`、`ui_theme` 等）。
- 新增团队文档体系：项目章程、需求规格、架构设计、数据契约、协作规范、开发计划、测试计划、编码规范、风险与决策、迁移说明及模板。
- 新增 CI 工作流、PR/Issue 模板与 11 项离线单元测试。

### Not included

- 原 `assignment-2`、`assignment-3` 与旧 `integration` 工作流/服务/页面未迁入。
- 原 `assignment1/benchmark.py` 因依赖旧 `integration.service` 未迁入，待新编排层完成后重建。
