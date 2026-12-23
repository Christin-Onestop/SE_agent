# 变更记录

本文档记录对项目结构、契约和功能的可见变更。格式参考 Keep a Changelog，版本号遵循语义化版本。

## [Unreleased]

- B 线新增版本化审批台账、编排入口、下游失效和恢复测试。[接入说明](docs/15-run-ledger.md)

- 作业二增加任务复验讨论、修订版试跑、网页自动检查和有限返工。[配置与测试记录](docs/auto-trial.md)

### Added

- 新增交付验收层（D 线，T2.4–T2.6、T3.2–T3.3）与 [交付与独立验收说明](docs/14-delivery.md)：
  - `delivery/spec.py` / `common.py`：规格规范化（原生 `DesignSpecification` 或契约 0.1）、`spec.md` 渲染与公共哈希/路径工具；
  - `delivery/test_matrix.py`：冻结测试矩阵（command / http / manual 用例、冻结文件哈希、`matrix_hash`）、`test.md` 与按规格生成用例草稿（T2.4/T2.6）；
  - `delivery/change_package.py`：规格 + 测试矩阵 + 独立验收测试的冻结变更包（`package_hash`）与 `reapprove_package` 重新审批记录（FR-27）；异常为 `ChangePackageError`，与 `package.PackageError` 区分；
  - `delivery/acceptance.py`：隔离副本执行独立验收、剔除模型密钥、严格判定 pytest/unittest 有效通过数、输出 `acceptance.json` 与逐用例日志（FR-25）；
  - `delivery/rtm.py`：需求 → 模块 → 任务 → 测试 → 证据追踪矩阵，P0（Must）缺口单列（FR-26/T2.5）；
  - `delivery/verify.py`：确定性 zip 导出、干净临时目录解压复验、清单差异（修改/缺失/新增/清单篡改）、冻结测试与验收记录比对、zip 路径安全（FR-28/29）；
  - `delivery/cli.py` / `__main__.py`：``python -m se_agent.delivery`` 的 `build-matrix` / `freeze` / `reapprove` / `accept` / `rtm` / `export` / `verify` 子命令。
- 冻结测试矩阵支持可移植占位符 ``{python}``（解析为当前解释器）与 ``{port}``（自动分配端口），矩阵不再绑定某台机器的解释器绝对路径，可在 Windows/Ubuntu/CI 间复用。
- 新增 `delivery/report.py` 与 CLI `report` 子命令（T4.1 降级实现）：汇总冻结包、独立验收、RTM 与复验结论为自包含 HTML/JSON 证据报告；未提供的证据显示「未提供」，证据与矩阵哈希不一致直接拒绝，所有动态文本做 HTML 转义。
- 新增 `examples/demo_delivery.py`（最小示例项目：冻结测试 → 独立验收 → RTM → 导出 → 干净目录复验 → 篡改拦截）与 `examples/demo_campus_acceptance.py`（基准样例实战：用 `campus-study-design.json` 与 C 线参考实现做 D 独立出题验收，含「改代码后重建清单」反例与 `report.html`）；CI 中运行两者临时目录版本。
- 新增 66 项交付验收层测试（二次完善后再增 13 项，共 79 项）与共用夹具 `tests/delivery_helpers.py`；`tests/test_delivery_change_package.py` 为变更包测试（与 C 线 `tests/test_delivery_package.py` 区分），`tests/test_delivery_interop.py` 验证 C 线 `package.py` 与 D 线 `verify.py` 共用清单的互操作与哈希变化诚实边界。
- 新增 CLI 入口 `se-agent-delivery`（等价 `python -m se_agent.delivery`）。
- 独立验收执行环境隔离加固（`delivery/acceptance.py`）：子进程剔除宿主 `PYTHONPATH`/`PYTHONHOME`/`VIRTUAL_ENV`、用户站点包、代理与各类凭据变量，固定 `PYTHONNOUSERSITE=1`、`PYTHONHASHSEED=0`、`NO_PROXY=127.0.0.1,localhost,::1`，同一交付包跨机器验收可复现（NFR-05/NFR-09）。
- 证据链一致性收紧：`verify._compare_recorded` 与 `report.collect_report` 除 `matrix_hash` 外，还校验证据类型/版本与绑定字段（验收 `package_hash`、复验 `change_package_hash`），重新审批后的旧证据不再被当作当前证据。
- 新增 `delivery/ledger.py` 与 CLI `ledger`（T3.4 下游侧可选桥接）：按 B 线 `Workflow.record_check` 接口把独立验收/干净复验结论映射为 `passed`/`manifest_hash`/`evidence`，接口未合入时明确报错、不静默跳过；`delivery` 核心仍不导入 `orchestration`。
- `examples/demo_campus_acceptance.py` 增加 `ledger_checks.json` 产物（两个节点的登记参数，不伪造审批凭据）；新增 `tests/test_delivery_ledger.py` 8 项（含真实 `Store`/`Workflow` 集成：双节点登记、去重与返工失效后旧凭据被拒）与隔离/一致性反例共 14 项测试；同步修正 B 线台账文档编号引用为 `docs/15-run-ledger.md`。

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
- 离线测试从 11 项增至 164 项（编排层与台账 47 项 + 交付清单/编码/导出包等 37 项 + 交付验收层 80 项），24 个测试文件。
- CI 增加 Ubuntu 与 Windows 矩阵，并在测试后运行两个交付验收离线演示。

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
