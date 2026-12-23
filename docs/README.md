# SE_agent 文档索引

> 文档是团队协作的单一事实来源之一：代码变了，对应文档与测试必须同 PR 更新。发现文档与实现不一致时，以代码和测试为准，并在同一 PR 修正文档。

## 建议阅读顺序

| 顺序 | 文档 | 内容 | 主要读者 |
|---|---|---|---|
| 1 | [01-charter.md](01-charter.md) | 项目背景、目标、范围、成功标准、角色 | 全员 |
| 2 | [02-requirements.md](02-requirements.md) | 功能/非功能需求与验收条件 | 全员 |
| 3 | [03-architecture.md](03-architecture.md) | 分层架构、模块地图、依赖规则 | 开发 |
| 4 | [04-contracts.md](04-contracts.md) | 黑板/规格等数据契约、编号与状态约定 | 开发、测试 |
| 5 | [05-collaboration.md](05-collaboration.md) | 分工、分支、PR、评审、会议、AI 使用 | 全员 |
| 6 | [06-plan-wbs.md](06-plan-wbs.md) | 里程碑、WBS、排期、关键路径 | 全员 |
| 7 | [07-testing.md](07-testing.md) | 测试分层、验收门禁、缺陷分级 | 全员 |
| 8 | [08-coding-standards.md](08-coding-standards.md) | 代码规范、导入方向、错误处理 | 开发 |
| 9 | [09-risk-decisions.md](09-risk-decisions.md) | 风险登记册与决策记录 | 全员 |
| 10 | [10-migration.md](10-migration.md) | assignment1 / assignment2 迁移的映射、改写与遗留项 | 开发 |
| 11 | [11-orchestration.md](11-orchestration.md) | 任务编排层：流程、状态机、证据不变量、CLI/界面与限制 | 开发、测试 |
| 12 | [12-handoff-contract.md](12-handoff-contract.md) | 规格与交接包 0.1 契约（人类可读版） | 开发、下游验收 |
| 13 | [13-sample-baseline.md](13-sample-baseline.md) | 全组开发基准样例规格与三线并行分工说明 | B、C、D |
| 14 | [14-delivery.md](14-delivery.md) | 交付与独立验收：测试冻结、变更包、验收、RTM、干净目录复验、篡改拦截与台账桥接 | 开发、测试 |
| 15 | [15-run-ledger.md](15-run-ledger.md) | 统一运行台账：审批入口、返工失效与中断恢复 | B、A、D |
| 16 | [16-c-to-d-handoff.md](16-c-to-d-handoff.md) | C→D 交接说明：交付层地基与独立验收接口 | D、C |

## 其他目录

- [adr/](adr/README.md)：架构决策记录（ADR）
- [templates/](templates/)：任务卡、PR、评审清单、会议纪要、周报与 ADR 模板
- 仓库根 [contracts/](../contracts/README.md)：版本化 JSON Schema 与契约说明

## 文档维护规则

1. 任何改变接口、目录、命令、状态含义的改动，都在同一 PR 更新本目录下对应文档。
2. 每次迭代结束更新 `CHANGELOG.md`；重大取舍写 ADR（编号递增，不删除旧记录，只标记被取代）。
3. 文档中的命令必须是可复制执行的，输出要真实；未验证的内容明确标注。
4. 归档的历史文档不删除，定期在月末整理。
