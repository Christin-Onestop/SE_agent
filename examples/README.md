# examples

存放可复制的示例输入、演示脚本与期望输出说明。

已有示例规格（`examples/specs/`，迁自 assignment-2）：

- `arithmetic-design.json`：四则运算网页规格，任务编排审批页默认载入；
- `online-bookstore-srs-v0.1.md`：在线书店 SRS（11 条 Must 需求，带验收列），用于演示 Markdown 规格适配；
- `todo-example.md`：待办事项摘要（未带验收列），用于演示“缺少验收条件时必须报错”。

规划中的示例（M1 完成时补齐）：

- `ideas/study-room.md`：校园自习空间查询想法
- `demo_requirements.py`：mock 全流程演示（想法 → `DesignSpecification`），输出到临时目录
- `expected/`：示例输出的结构说明（不存大文件）

离线命令行示例（不调用模型）：

```bash
uv run python -m se_agent.orchestration import-spec \
  examples/specs/online-bookstore-srs-v0.1.md \
  --project-id bookstore --project-name 在线书店 --spec-id DS-BOOKSTORE-001 \
  --output data/bookstore-spec.json
uv run python -m se_agent.orchestration --plan tests/fixtures/todo-plan.json validate
```

约定：示例必须无需真实 API 密钥即可运行；涉及真实模型的脚本单独命名并明确提示会消耗额度。
