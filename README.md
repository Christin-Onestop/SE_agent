# SE_agent · 协助完成软件工程全过程的智能体

SE_agent 是一个本地多 Agent 工作台，把一条软件工程主链路拆成三条协作主线：从一句想法，经多角色论证产出需求规格，再拆解为任务计划，最终生成项目代码并独立验收，全程留下可核验的证据与哈希。

> 核心理念：**结论必须有证据，交付必须可复验。** 没有跑过的检查写 `not_run`，跳过的检查写 `skip`，失败的门禁原样记录退出码，绝不用默认值伪装通过，也不把 `failed` 改写为完成。

## 三条主线

| 主线 | 名称 | 输入 → 输出 | 代码位置 | 现状 |
|---|---|---|---|---|
| 一 | **需求生成** | 想法 → 多体讨论 → 建设方案 → 需求规格 `DesignSpecification` | `src/se_agent/requirements/` | 已迁入（黑板四角色论证 / 协商 / 收敛 / 追踪 + 讨论面板） |
| 二 | **需求解析** | 规格 → 任务分解 → 编排器（独立原型） | `src/se_agent/orchestration/` | 已迁入（规格导入、质量循环、状态机、执行证据、交接包校验） |
| 三 | **项目实现** | 确认方案 → 生成项目代码 → 验收 | `src/se_agent/orchestration/` 执行侧 + 规划中的 `delivery/` | 部分（执行 Agent 有证据、人工验收、交接包）；独立验收 / RTM / 干净目录复验待做 |

```text
想法 ──► 需求生成 ──► DesignSpecification ──► 需求解析 ──► 任务计划(冻结 test.md) ──► 项目实现(编码) ──► 项目实现(验收) ──► 交付包(可复验)
        (主线一)            (A→B 交接)           (主线二)           (B→C 交接)          (主线三·C)        (主线三·D)
```

## 当前进度

| 阶段 | 内容 | 状态 |
|---|---|---|
| 0 | 项目骨架、团队文档、质量门禁（CI + 42 项离线测试） | 已完成 |
| 主线一 | 需求生成引擎（多角色论证 / 协商 / 收敛 / 需求规格）+ 讨论面板 | 已迁入 `requirements/` |
| 主线二 | 任务编排层（规格导入、任务计划与审批、依赖调度、执行证据、人工验收、交接包校验） | 已迁入并改造到 `orchestration/` |
| 主线三 | 需求层阶段编排与统一运行台账 | 待开始 |
| 主线三 | 独立验收、需求追踪矩阵（RTM）、整体交付清单与干净目录复验 | 待开始 |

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
uv run pytest -q          # 当前 42 项离线测试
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

真实模型调用需要在项目根目录复制 `.env.example` 为 `.env` 并填写自己的密钥；离线测试与 mock 不需要密钥。**不要把 `.env` 或任何真实密钥提交到仓库。**

## 目录结构

```text
SE_agent/
├── README.md / CONTRIBUTING.md / AGENTS.md / CHANGELOG.md
├── pyproject.toml / .env.example / .gitignore / .python-version
├── .github/                     CI、PR 模板、Issue 模板
├── src/se_agent/
│   ├── core/                    共享内核：数据结构、模型接入、存储、展示与主题
│   ├── requirements/            主线一：需求生成（论证、协商、收敛、追踪、讨论面板）
│   └── orchestration/           主线二/三：任务编排（计划校验/审核、状态机、执行证据、交接契约）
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
- 计划与验收：`docs/06-plan-wbs.md`、`docs/07-testing.md`
- 迁移记录：`docs/10-migration.md`

## 许可与说明

课程项目内部使用。模型输出、运行日志与交付物可能包含需求原文，不要上传到公开渠道。
