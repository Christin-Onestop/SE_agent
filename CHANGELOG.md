# 变更记录

本文档记录对项目结构、契约和功能的可见变更。格式参考 Keep a Changelog，版本号遵循语义化版本。

## [Unreleased]

### Fixed

- 修复核心模型层未加载 `.env` 导致需求论证读不到密钥的问题：`load_dotenv` 原来只在 `orchestration/agent.py` 的 `request_json()` 中调用，`RequirementsEngine → ModelRunner` 链路未加载项目 `.env`。现于 `core/models.py` 新增 `load_project_env()`（当前工作目录优先、仓库根兜底、不覆盖显式环境变量）并在模块级调用，`agent.py` 复用同一函数；新增 2 项回归测试 `tests/test_project_env.py`。

- 修复流程默认模式：`flow` 默认 `mode` 由 `mock` 改为 `deepseek`（默认调用真实模型），并修复 `run_requirements` 中 `RunConfig(mode="auto")` 的非法值 bug（合法值仅 `mock`/`deepseek`/`api`）。

### Added

- 顶层整合界面 Crucible 四项 P0 整改（依赖声明 / 交付闭环 / 断点续跑 / 并发与恢复）：
  - 显式声明 `uvicorn` 依赖（`pyproject.toml` + `uv.lock`），`server.py` 顶部 import，入口 `main()` 冒烟测试；
  - 打通 `target_dir`：`flows` 表幂等加列 + `create_flow`/`set_target_dir` + `POST /api/flows/{id}/target` + delivery 阶段前置校验（存在/是目录/含 `manifest.json`）+ 前端交付目录输入框，交付验收从「永远 skipped」变为可真正跑独立验收；
  - 修好 `pipeline.resume()` 上下文恢复：证据链存完整 result，`recorded_inputs()`/`completed_results()` 从证据链重建输入与已完成阶段产物，`resume(**inputs)` 自动恢复旧输入并允许覆盖补缺，CLI `resume` 子命令补齐 `--idea/--spec/--plan/--target/--package`；
  - flow 状态机加原子性与中断恢复：`BEGIN IMMEDIATE` 事务 + `claim_stage`/`approve_stage`/`reject_stage`/`fail_stage`/`finish_stage` 状态 CAS + 启动时 `recover_running()`，前端防重复点击。
  - 新增测试 14 项（flow 7 项 + pipeline 2 项 + 入口 1 项 + env 2 项…），详见 `tests/test_flow.py`、`tests/test_pipeline.py`。

- B 线新增版本化审批台账、编排入口、下游失效和恢复测试。[接入说明](docs/14-run-ledger.md)

- 作业二增加任务复验讨论、修订版试跑、网页自动检查和有限返工。[配置与测试记录](docs/auto-trial.md)

### Added

- 新增顶层整合界面 `src/se_agent/flow/`（三主线一条龙，传统前后端，替代原 `integration/app.py` 的 Streamlit 方案）：FastAPI 后端 + 单页 HTML/JS 前端 + SQLite 持久化，把需求论证、任务编排、交付验收串成**一条线性流程**，每条线完成后停下等人工检查（批准 / 编辑产物后重跑 / 驳回附理由），再继续下一条线。核心为 `flow_store.py`（状态+产物+检查记录持久化）、`flow_engine.py`（线性状态机）、`stages.py`（三线桥接）、`server.py`（HTTP 端点）与 `static/index.html`（单页前端）。默认 `mode="mock"` 离线可跑通；入口 `se-agent-flow`（`python -m se_agent.flow`）。新增 12 项离线测试 `tests/test_flow.py`。移除不再需要的 `streamlit` 依赖与上一版 Streamlit 工作台。

- 顶层整合界面定名 **Crucible（熔炉）** 作为网页标题与产品名，前端采用 Linear 风格深色主题（近黑分层、靛紫强调、状态色纪律、Inter + 等宽字体）；三线产物改为结构化可视化（需求规格清单、任务分解表、测试矩阵与 RTM 追踪矩阵），替代裸 JSON，并保留「查看/编辑原始 JSON」入口以便人工改动。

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
- 新增 66 项交付验收层测试与共用夹具 `tests/delivery_helpers.py`；`tests/test_delivery_change_package.py` 为变更包测试（与 C 线 `tests/test_delivery_package.py` 区分），`tests/test_delivery_interop.py` 验证 C 线 `package.py` 与 D 线 `verify.py` 共用清单的互操作与哈希变化诚实边界。
- 新增 CLI 入口 `se-agent-delivery`（等价 `python -m se_agent.delivery`）。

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
- 离线测试从 11 项增至 145 项（编排层 42 项 + 交付清单/编码/导出包等 37 项 + 交付验收层 66 项）。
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
