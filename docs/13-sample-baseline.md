# 样例基准规格与分工使用说明

> 面向组内 B、C、D 三线的开发基准。组长（A）已定稿一份可端到端跑通的样例规格，
> 三线都拿它当占位输入并行开发，谁都不阻塞谁。真正的串行只在三个交接点（见 §4）。

## 1. 基准样例是什么

`examples/specs/campus-study-design.json` —— 主题「校园自习空间查询」，
原生 `DesignSpecification` 格式，已通过 `validate_spec` 与契约 0.1 转换校验。

| 维度 | 内容 |
|---|---|
| 需求 | 6 条：R-001~R-005（Must）+ R-006（Should），每条带可执行验收条件 |
| 模块 | MOD-01 数据层 / MOD-02 服务层 / MOD-03 前端 |
| 接口 | IF-001 `GET /api/spaces`（服务→前端）/ IF-002 数据读取（数据→服务） |
| 约束 | 仅模拟数据、Python 标准库 `http.server`、接口只读 |
| 假设 | ≥3 栋楼、4 个时段、≥8 条记录 |

## 2. 三线各自怎么用它（现在就能并行做）

### B · 需求解析（orchestration）

拿样例规格跑规格导入与计划生成，不必等 A 的真实产出：

```bash
mkdir -p data   # import-spec 不会自动创建输出目录，需先建

# 1) 原生 DesignSpecification 直接转契约 0.1（离线，不调模型）
uv run python -m se_agent.orchestration import-spec \
  examples/specs/campus-study-design.json \
  --output data/campus-study-spec.json

# 2) 任务分解（需要模型；离线开发可先跳过，用 quality-decompose 的 mock 路径）
uv run python -m se_agent.orchestration quality-decompose \
  data/campus-study-spec.json --output data/review-bundle.json
```

- 校验点：`import-spec` 输出的 `spec.spec.content_hash` 是否以 `sha256:` 开头；
  分解出的计划是否覆盖全部 6 条需求、依赖无环（`validate` 子命令可查）。

### C · 项目实现-编码（delivery）

按样例规格的模块/接口生成多文件项目（这是 T5.1 前的"人工踩点"，可先手写一个参考实现）：

```text
campus-study/
├── data.py        # MOD-01：只读模拟空间数据（≥8 条，覆盖全部楼宇与时段）
├── server.py      # MOD-02：http.server 暴露 GET /api/spaces
└── static/
    ├── index.html # MOD-03：列表 + 楼宇/时段筛选 + 关键词搜索
    ├── app.js
    └── style.css
```

- 接口契约以 IF-001 为准：`GET /api/spaces` 每项含 `id/name/building/hours/source/updated_at`。
- 生成后交给你自己的 `delivery/manifest.py`：`build_manifest()` 产出清单、`verify_manifest()` 自检篡改。

### D · 项目实现-验收（delivery/tests）

先不碰 C 的代码，直接按 6 条验收条件写**独立验收用例**（测试冻结的 test.md 骨架）：

| 需求 | 验收用例要点 |
|---|---|
| R-001 | 页面加载后列表非空，每行 5 字段无空白 |
| R-002 | 选楼宇后列表只含该楼宇；选「全部」恢复 |
| R-003 | 选时段后只含覆盖该时段的空间 |
| R-004 | `GET /api/spaces` 返回 200 且 JSON 数组非空 |
| R-005 | 页面可见非空的「来源」与「更新时间」 |
| R-006 | 关键词模糊匹配（忽略大小写） |

- 出题原则：D 独立出题，不与 C 同源（见 `docs/05-collaboration.md` §4）。
- **已实现（D 线，2026-12-23）**：`examples/demo_campus_acceptance.py` 按上表独立出题
  6 例（5 个 unittest 命令用例 + 1 个 HTTP 用例），对上述参考实现 + `manifest.json`
  跑 `verify_manifest()` → 冻结测试矩阵与变更包 → 独立验收 → RTM → 导出 → 干净目录复验 →
  「改代码并重建清单」篡改反例，并产出 `report.html`；命令与文档见
  [14-delivery.md](14-delivery.md) 第 7 节。CI 中运行该演示的临时目录版本。

## 3. 为什么这样能并行

- 三线的**代码目录互不重叠**：`orchestration/`（B）、`delivery/`（C）、`tests/`（D），
  只要守住「各写各的目录」，就不会有 Git 冲突。
- 唯一的共同输入是这份样例规格文件，它是**只读基准**，三线都引用、不修改。
- 共享文件（`core/schemas.py`、`pyproject.toml`、`README.md`、`docs/01/02/04` 等）
  有唯一写入人约定，需要改时先提 Issue/PR 沟通（见 `docs/05-collaboration.md` §1）。

## 4. 真正的串行点（只有三个交接）

```text
A ──DesignSpecification──▶ B ──已批准计划+冻结 test.md──▶ C ──代码+交付清单──▶ D
```

1. **A → B**：A 定稿真实规格（样例规格可先行开发）。
2. **B → C**：B 冻结任务计划与 `test.md`（C 在此之前先用样例规格踩点代码生成）。
3. **C → D**：C 交付代码 + `manifest.json`（D 在此之前先写好独立验收用例）。

## 5. 一句话总结

> 用这份样例规格当"占位输入"，B、C、D 现在就能同时开工各自的独立部分；
> 真正互相等待的只有三个交接文件，交接时各自对齐即可，不需要全程串行等。
