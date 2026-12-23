# Crucible · 协助完成软件工程全过程的智能体

> 项目代号 SE_agent，产品名 **Crucible（熔炉）**——把一句想法熔炼成可信交付的软件。

Crucible 是一个本地多 Agent 工作台，把一条软件工程主链路拆成三条协作主线：从一句想法，经多角色论证产出需求规格，再拆解为任务计划，最终生成项目代码并独立验收，全程留下可核验的证据与哈希。

> 核心理念：**结论必须有证据，交付必须可复验。** 没有跑过的检查写 `not_run`，跳过的检查写 `skip`，失败的门禁原样记录退出码，绝不用默认值伪装通过，也不把 `failed` 改写为完成。

## 三条主线

| 主线 | 名称 | 输入 → 输出 | 代码位置 | 现状 |
|---|---|---|---|---|
| 一 | **需求生成** | 想法 → 多体讨论 → 建设方案 → 需求规格 `DesignSpecification` | `src/se_agent/requirements/` | 已迁入（黑板四角色论证 / 协商 / 收敛 / 追踪 + 讨论面板） |
| 二 | **需求解析** | 规格 → 任务分解 → 编排器（独立原型） | `src/se_agent/orchestration/` | 已迁入（规格导入、质量循环、状态机、执行证据、交接包校验） |
| 三 | **项目实现** | 确认方案 → 生成项目代码 → 验收 | `src/se_agent/orchestration/` 执行侧 + `delivery/` | 交付验收层已实现（清单哈希、测试冻结、独立验收、RTM、干净目录复验与篡改拦截）；执行生成侧持续完善 |

```text
想法 ──► 需求生成 ──► DesignSpecification ──► 需求解析 ──► 任务计划(冻结 test.md) ──► 项目实现(编码) ──► 项目实现(验收) ──► 交付包(可复验)
        (主线一)            (A→B 交接)           (主线二)           (B→C 交接)          (主线三·C)        (主线三·D)
```

## 当前进度

| 阶段 | 内容 | 状态 |
|---|---|---|
| 0 | 项目骨架、团队文档、质量门禁（CI + 离线测试） | 已完成 |
| 主线一 | 需求生成引擎（多角色论证 / 协商 / 收敛 / 需求规格）+ 讨论面板 | 已迁入 `requirements/` |
| 主线二 | 任务编排层（规格导入、任务计划与审批、依赖调度、执行证据、人工验收、交接包校验） | 已迁入并改造到 `orchestration/` |
| 主线三 | 交付验收层：测试冻结与变更包、独立验收、RTM、清单哈希、干净目录复验与篡改拦截 | 已实现 `delivery/`（D 线，离线测试） |
| 主线三 | 交付证据报告（T4.1 降级：命令行 + 自包含 HTML/JSON 报告） | 已实现 `delivery report` |
| 整合层 | 顶层整合界面 Crucible（三主线一条龙，传统前后端） | 已实现 `flow/`（FastAPI + 单页前端 + SQLite，逐线人工检查门禁） |
| 整合层 | 需求论证引擎与证据链编排（Pipeline / 断点续跑 / 证据回放） | 已实现 `pipeline/` |
| 主线三 | 浏览器关键路径 smoke / 跨模型独立审校 | 有余力再做（P2） |

## 团队分工（4 人）

| 主线 | 负责 | 主要工作 |
|---|---|---|
| 一·需求生成 | A（兼组长/架构） | `requirements/` 规则与提示词、讨论面板、范围与集成 |
| 二·需求解析 | B | `orchestration/` 规格导入、任务分解、状态机、CLI、存储 |
| 三·项目实现（编码） | C | 执行侧、`delivery/` 代码生成与工具循环编码、交付物清单 |
| 三·项目实现（验收） | D | `delivery/` 独立验收、RTM、干净目录复验与篡改拦截、测试与 CI、README |

详细分工、评审矩阵与交接约定见 [docs/05-collaboration.md](docs/05-collaboration.md)。

## 快速开始

前置：Python 3.11、[uv](https://docs.astral.sh/uv/)。

```bash
uv sync --group dev
uv run pytest -q          # 当前 180 项离线测试
uv run ruff check .
```

离线演示编排层（不调用模型、不需要密钥）：

```bash
# 1) 规格导入（Markdown 适配或 JSON 契约校验）
uv run python -m se_agent.orchestration import-spec \
  examples/specs/online-bookstore-srs-v0.1.md \
  --project-id bookstore --project-name 在线书店 --spec-id DS-BOOKSTORE-001 \
  --output data/bookstore-spec.json

# 2) 校验任务计划（示例计划见 tests/fixtures/todo-plan.json）
uv run python -m se_agent.orchestration --plan tests/fixtures/todo-plan.json validate

# 3) 交接包离线校验
uv run python -m se_agent.orchestration verify-handoff <交接包目录>
```

需要模型才能运行的步骤（`decompose`、`quality-decompose`、`agent-run`）以及规格审批页、执行看板的使用方式，见 [docs/11-orchestration.md](docs/11-orchestration.md) 第 6 节。

交付验收闭环（D 线，离线、不调用模型）：

```bash
# 最小示例：参考交付清单 → 冻结测试 → 独立验收 → RTM → 导出 → 干净目录复验 → 篡改拦截
uv run python examples/demo_delivery.py --out data/delivery-demo

# 基准样例实战：用全组基准规格与 C 线参考实现独立出题验收，并产出 report.html
uv run python examples/demo_campus_acceptance.py --out data/campus-acceptance

# 或分步使用：build-matrix / freeze / accept / rtm / export / verify / reapprove / report
uv run python -m se_agent.delivery --help
uv run python -m se_agent.delivery report --package data/campus-acceptance/change_package \
  --acceptance data/campus-acceptance/acceptance/acceptance.json \
  --rtm data/campus-acceptance/rtm.json \
  --verification data/campus-acceptance/verify/verification.json \
  --out data/campus-acceptance/report.html
```

说明见 [docs/14-delivery.md](docs/14-delivery.md)。

### 顶层整合界面 Crucible

产品名 **Crucible（熔炉）**——把想法熔炼成可信交付的软件。三条主线串成**一条线性流程**，
每完成一条线就停下等人工检查（可批准 / 编辑后重跑 / 驳回），再继续下一条线。
后端 FastAPI + 前端单页 HTML/JS（Linear 风格深色主题）+ SQLite 持久化：

```bash
# 启动后端，浏览器打开 http://127.0.0.1:8511
uv run se-agent-flow
# 或
uv run python -m se_agent.flow
```

默认调用真实模型（DeepSeek），需先在项目根复制 `.env.example` 为 `.env` 并填写密钥；
离线演示可设 `SE_AGENT_MODE=mock`（无需密钥，任务编排给示例骨架、交付缺目录时如实标注未验收，不伪造结果）。

流程：`需求论证 → [人工检查] → 任务编排 → [人工检查] → 交付验收 → [人工检查] → 完成`。
三线产物以结构化卡片/表格/追踪矩阵可视化（规格清单、任务分解表、测试矩阵与 RTM），
并保留「查看/编辑原始 JSON」入口以便人工改动。
接口文档见 `/docs`（Swagger）。

**使用说明（三步走通一条线）：**

1. **发起流程**——在首页输入一句想法（如"做一个校园学习助手"），点「开始熔炼」，
   进入**需求论证**主线：多角色黑板论证后自动停在「待人工检查」。
2. **逐线人工检查**——检查人查看当前线产物（规格 / 计划 / 验收报告），有三种动作：
   - **批准**：通过，进入下一条主线；
   - **编辑后重跑**：在「查看/编辑原始 JSON」里改产物文本，提交后重新校验，通过再批准；
   - **驳回**（附理由）：本线回到可重跑状态。
3. **直至完成**——依次走过需求论证 → 任务编排 → 交付验收，最后一关批准后流程收口为 `done`，
   全程证据与哈希留痕，可在运行台账回放。

**模式切换**：默认调用真实模型（DeepSeek），需在项目根复制 `.env.example` 为 `.env`
并填写密钥。离线演示可设 `SE_AGENT_MODE=mock`（无需密钥，此时任务编排给出的是
示例计划骨架、交付验收缺交付目录时如实标注"未验收"，均不伪造结果）。
**不要把 `.env` 或任何真实密钥提交到仓库。**

可通过 `?flow=<id>` 深链接直接打开某个流程；更多细节见 [docs/17-flow.md](docs/17-flow.md)。

## 目录结构

```text
SE_agent/
├── README.md / CONTRIBUTING.md / AGENTS.md / CHANGELOG.md
├── pyproject.toml / .env.example / .gitignore / .python-version
├── .github/                     CI、PR 模板、Issue 模板
├── src/se_agent/
│   ├── core/                    共享内核：数据结构、模型接入、存储、展示与主题
│   ├── requirements/            主线一：需求生成（论证、协商、收敛、追踪、讨论面板）
│   ├── orchestration/           主线二/三：任务编排（计划校验/审核、状态机、执行证据、交接契约）
│   ├── pipeline/                整合编排层（证据链、阶段门禁、需求论证引擎、断点续跑）
│   ├── flow/                    顶层整合界面（三主线一条龙，FastAPI + 单页前端 + SQLite）
│   └── delivery/                主线三·验收：清单哈希、测试冻结、独立验收、RTM、干净目录复验
├── tests/                       单元测试、夹具（fixtures/）与共享辅助
├── docs/                        项目与团队文档（先读 docs/README.md）
├── contracts/                   版本化 JSON Schema（规格契约、交接包 manifest）
├── benchmarks/                  对照实验（待重建，见 docs/10-migration.md）
├── examples/                    示例输入（examples/specs/）与演示脚本约定
├── scripts/                     开发辅助脚本
└── data/                        本地运行数据（已忽略）
```

## 文档入口

- 新成员：`docs/README.md` → `docs/01-charter.md` → `docs/03-architecture.md`
- 开发前：`docs/04-contracts.md`、`docs/05-collaboration.md`、`docs/08-coding-standards.md`
- 编排层：`docs/11-orchestration.md`、`docs/12-handoff-contract.md`
- 整合编排层（Pipeline / 证据链 / 需求论证引擎）：`docs/16-pipeline.md`
- 顶层整合界面 Crucible：`docs/17-flow.md`
- 交付与验收：`docs/14-delivery.md`（测试冻结、变更包、独立验收、RTM、干净目录复验）
- 计划与验收：`docs/06-plan-wbs.md`、`docs/07-testing.md`
- 迁移记录：`docs/10-migration.md`

## 许可与说明

课程项目内部使用。模型输出、运行日志与交付物可能包含需求原文，不要上传到公开渠道。
