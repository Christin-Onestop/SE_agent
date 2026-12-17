# 架构决策记录（ADR）

记录对架构、契约或工程方式有长期影响的决策。格式见 `docs/templates/adr-template.md`。

- 状态：`提议` → `已接受` / `已拒绝` / `被 ADR-NNNN 取代`
- 编号只增不复用；不删除历史记录；被取代时同时更新状态与链接

## 索引

| 编号 | 标题 | 状态 | 日期 |
|---|---|---|---|
| [0001](0001-src-layout.md) | 采用 `src/` 包布局与模块分层 | 已接受 | 2026-12-17 |
| [0002](0002-copy-shared-kernel.md) | 只迁入需求层依赖的共享内核 | 已接受 | 2026-12-17 |
| [0003](0003-adopt-assignment2-orchestrator.md) | 迁入 assignment-2 编排层并剔除书店模板演示 | 已接受 | 2026-12-17 |
| [0004](0004-reference-positioning.md) | 相对参考项目 Harnessless 的定位与边界 | 已接受 | 2026-12-17 |
