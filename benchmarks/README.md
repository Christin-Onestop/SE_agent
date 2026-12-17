# benchmarks

本目录用于可重复的离线对照实验（例如“单角色直出 vs 多角色论证”的质量与成本对比）。

当前为空：原 `assignment1/benchmark.py` 依赖旧 `integration.service` 与下游构建链路，未随本次迁移带入。计划在 M1 编排入口完成后，基于 `ModelRunner` + `Store` + `mock` 重建，详见 `docs/10-migration.md` 与 `docs/06-plan-wbs.md`。

约定：

- 只用 mock 模型或显式记录的真实调用运行；结果写入 `data/benchmarks/<run>/`（不提交）。
- 输出包含 `protocol.json`、结果汇总与复现命令。
- 不把对照实验当验收门禁；它用于回答“多角色是否真的带来收益”。
