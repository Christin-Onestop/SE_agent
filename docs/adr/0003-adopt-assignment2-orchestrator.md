# ADR-0003：迁入 assignment-2 编排层并剔除书店模板演示

- 状态：已接受
- 日期：2026-12-17
- 决策人：小组
- 相关：[docs/11-orchestration.md](../11-orchestration.md)、[docs/03-architecture.md](../03-architecture.md)、[docs/10-migration.md](../10-migration.md)

## 背景

需求生成层已经可以产出 `DesignSpecification`，但“规格 → 任务计划 → 依赖调度 → 执行证据 → 人工验收 → 交接包”仍为空白。原 `SE-Agents/assignment-2` 已实现一版可运行的编排原型（计划校验、LangGraph 分解/审核/修订、SQLite 状态机、执行 Agent 证据、交接包导出与校验），但存在三类问题：

1. 导入路径绑定旧的 `orchestrator` / `integration` 顶层包，无法在 `se_agent` 包内直接使用；
2. 附带仅服务“书店”案例的本地模板执行器（`executor.py`、`assembly.py`、`templates/`）和对应 CLI/看板分支；
3. 规格审批页与看板混入了作业二的端口、标题、环境变量与硬编码案例标签。

## 决策

1. 在 `src/se_agent/orchestration/` 新建编排层，迁入 `plan`、`quality`、`agent`、`agent_executor`、`engine`、`contracts`、`cli`、`spec_ui`、`dashboard`，并统一改写为 `se_agent.orchestration.*` / `se_agent.core.*` 导入。
2. **剔除**书店模板执行器、组装逻辑与 `templates/`；移除 CLI 的 `run` / `assemble` 与看板的 `run` 分支。任务执行只保留“执行 Agent（模型）”与“人工任务”两条路径。
3. 从 `assignment-3/assignment3/handoff.py` 吸收离线校验逻辑到 `orchestration/handoff.py`，并新增 `verify-handoff` 子命令，使交接包可以在不调用模型的情况下校验清单、哈希与验收记录。
4. 新增依赖 `pyyaml`（计划 YAML 读取/示例）与 `langgraph`（质量循环状态图）；两者在原作业二已使用，版本沿用 `PyYAML>=6,<7`、`langgraph>=1,<2`。
5. 样例规格放入 `examples/specs/`，JSON Schema 放入 `contracts/`，审批记录与运行数据仍写入 `data/`（已忽略）。
6. 规格审批页的默认作品改为 `SE_agent` 文案，环境变量改为 `SE_AGENT_SAMPLE_SPEC`、`SE_AGENT_DATA_DIR`、`SE_AGENT_DASHBOARD_URL`，看板 `--plan` 改为必填。
7. 迁移过渡期允许 `orchestration/agent.py` 直接使用 OpenAI SDK 完成单次 JSON 调用（原实现并已有单测）；这违反 `docs/08-coding-standards.md` 的统一 `ModelRunner` 规则，登记为例外，后续单独收敛到 `core/models.py`。

## 理由

- 复用已通过离线测试的确定性状态机与证据校验，比重新实现更快形成“规格 → 计划 → 执行 → 验收 → 交接包”闭环。
- 剔除只绑定书店案例的模板代码，避免“看起来能离线生成代码”的假象；剩余路径要么调用模型并留证据，要么要求人工操作。
- 交接包校验放在编排层内部，解除对 `assignment-3` 的依赖，符合“单一项目、单向依赖”的方向。
- 保留 0.1 契约常量（`produced_by="homework2"`、`target="homework3"`）避免破坏既有 JSON Schema 与测试；重命名留待后续 major 版本。

## 后果

- 正向：编排层 31 个模块级行为（计划校验、并发 CAS、重启恢复、证据篡改拒绝、原始响应保留、规格/交接契约、Markdown 适配）都有离线测试，`pytest` 从 11 项增至 42 项。
- 负向：`core/planning.py` 的旧 `DevelopmentPlan` 与编排层计划 dict 并存，存在概念重复（风险 R13）；`agent.py` 绕过 `ModelRunner`，无 token 预算/调用台账（风险 R14）。
- 未迁入书店演示数据（`task-plan-v0.1.yaml`、`specs/online-bookstore-srs-v0.1.md` 之外的计划文件、已彩排审核记录）；需要时按新流程重新生成。
- 质量循环依赖真实模型；CI 与本地测试继续使用 monkeypatch/mock，不访问网络。

## 备选方案

- **不迁入、在 M2 重写**：能保持代码风格统一，但会重复实现已测试的状态机、证据与交接逻辑，时间成本高，拒绝。
- **整包复制 assignment-2**：改动最小，但会带入书店模板、作业二标题与旧依赖，且与 `se_agent` 导入冲突，拒绝。
- **把 `orchestration` 拆到 `planning/` 与 `delivery/` 两个包**：与现有 M1–M3 规划名义更贴近，但会拆散同一状态机与契约模块、增加导入跳转；本轮保持一个 `orchestration/` 包，后续如需按职责拆分再写 ADR。
