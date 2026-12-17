# ADR-0001：采用 `src/` 包布局与模块分层

- 状态：已接受
- 日期：2026-12-17
- 决策人：小组
- 相关：[docs/03-architecture.md](../03-architecture.md)、[docs/08-coding-standards.md](../08-coding-standards.md)

## 背景

原作业代码放在 `assignment-1/assignment1`，与旧 `integration/`、`assignment-2/3` 混在一个仓库，导入依赖 `integration.*` 与 `assignment1.*` 两种顶层包名。项目要继续扩展编排、验收与交付层，需要清晰边界与单向依赖，并避免“作业目录”命名带来的范围混乱。

## 决策

1. 新建独立目录 `SE_agent/`，采用 `src/` 布局：`src/se_agent/`，测试放 `tests/`，文档放 `docs/`。
2. 包内分两层：`se_agent.core`（共享内核）与 `se_agent.requirements`（需求生成）。
3. 依赖方向固定为 `requirements → core`；`core` 不导入 `requirements`。原 `reporting.py` 因组合需求输出而放入 `requirements/`。
4. 统一改写导入路径；不保留 `assignment1` / `integration` 旧顶层包名。

## 理由

- 标准包布局便于 `uv sync`、打包与后续拆分子包（`orchestration`、`delivery`、`ui`）。
- 旧目录保持只读，便于对照与回滚；新项目不再背负作业二、三的旧代码。
- 单向依赖让核心规则可被任意上层复用，也便于测试与未来替换前端/编排框架。

## 后果

- 迁入文件需改写导入并重新排序（已由 Ruff 修复）；后续新增模块必须遵守方向。
- 旧 `integration.service`、`workflow` 等不随迁，编排层需要在 M1 重新实现。
- `pyproject.toml` 的 `pythonpath` 同时包含 `src` 与 `tests`，兼容不安装直接运行测试。

## 备选方案

- 保留原 `assignment1/` + `integration/` 顶层包：改动最小，但边界混乱、继续与旧作业耦合，拒绝。
- 把全部旧代码搬入新仓库再删减：带入 assignmen-2/3 与旧编排，维护成本高，拒绝。
