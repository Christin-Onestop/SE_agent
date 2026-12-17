# Contracts (draft 0.1)

本目录保存版本化的交接 JSON Schema：

- `design_spec.schema.json` — 需求层输出 / 编排层输入的设计规格契约。
- `orchestration_handoff.schema.json` — 编排层输出的交接包 manifest 契约。

人类可读契约、示例与待确认问题见 `docs/12-handoff-contract.md`。

实现与命令：

- `src/se_agent/orchestration/contracts.py` — 规格校验、Markdown 适配、计划契约映射、交接包导出。
- `src/se_agent/orchestration/handoff.py` — 交接包离线校验。
- `uv run python -m se_agent.orchestration import-spec <input> --output spec.json`
- `uv run python -m se_agent.orchestration --plan <plan> --db <db> export-handoff --spec spec.json --out handoff/`
- `uv run python -m se_agent.orchestration verify-handoff handoff/`

版本规则：新增可选字段属于 minor；删除或改变必填字段/语义属于 major；未知未来字段放在 `extensions` 中，旧读取方可以忽略。
