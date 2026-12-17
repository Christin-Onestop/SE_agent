# ADR-0002：只迁入需求层依赖的共享内核

- 状态：已接受（“不迁 assignment-2/3”部分已被 [ADR-0003](0003-adopt-assignment2-orchestrator.md) 更新：编排层已按需迁入，`benchmark.py` 与旧工作流仍不迁）
- 日期：2026-12-17
- 决策人：小组
- 相关：[docs/10-migration.md](../10-migration.md)、[docs/04-contracts.md](../04-contracts.md)

## 背景

原 `assignment1` 并非自包含：它从 `integration` 导入数据结构、模型调用、SQLite 存储、提示词、mock、展示与主题等模块。用户明确只保留作业一内容，不带作业二、作业三与旧工作流。

## 决策

只迁入 `assignment1` 实际 import 的 13 个 `integration` 模块到 `src/se_agent/core/`（`reporting.py` 放 `requirements/`），并保持其内容基本不变，仅改写导入与排序。以下内容不迁入：

- `integration.service`、`workflow`、`app`、`cli`、`engineering_ui`、`task_execution`、`demo_sessions`、`windows_io` 等；
- `assignment-2/`、`assignment-3/`；
- `assignment1/benchmark.py`（依赖旧 `Service`，待 M1 重建）。

## 理由

- 需求层的核心规则（论证、协商、收敛、追踪）实际只依赖这些内核模块；迁入后可导入、可测试、可离线运行。
- `core` 模块里虽然保留了部分为旧下游准备的字段/提示词（如 `planning.py` 的任务模型、`prompts.py` 的全局任务表），但暂不删，以免破坏 `schemas` 引用与已迁移行为；后续按需清理。
- 避免为“只保留作业一”而重写 1 万多行共享代码，降低迁移风险。

## 后果

- `core` 暂时偏大，包含未来阶段会用到的模型与提示词；在架构文档标注为共享内核，后续可拆分。
- `ProjectAcceptance`、`Engineering` 等下游模型仍保留在 `schemas.py`/`planning.py`，作为未来交付层的契约起点。
- 旧 `Service` 编排缺失：M1 必须补一个最小编排入口与运行台账，才能完整跑通需求流程（当前仅有库与纯规则测试）。

## 备选方案

- 立即把 `core` 拆成 `schemas/models/storage/ui` 多个包：收益有限、改动面大，推迟到有第二个消费层时再做。
- 把 `integration` 整个复制过来：违背“不要作业二/三”的范围，且带回旧工作流耦合，拒绝。
