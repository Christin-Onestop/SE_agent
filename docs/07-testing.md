# 测试与验收计划

## 1. 质量目标与当前基线

- 当前（2026-12-23，D 线二次完善后）：24 个测试文件、**164 项离线单元测试全部通过**（Windows 本机全量约 2–4 分钟，包含真实子进程与 HTTP 服务用例）；`ruff check .` 0 问题。其中 D 线共 80 项：`test_delivery_test_matrix.py` 10、`test_delivery_change_package.py` 6、`test_delivery_acceptance.py` 22、`test_delivery_rtm.py` 7、`test_delivery_verify.py` 12、`test_delivery_cli.py` 3、`test_delivery_tokens.py` 3、`test_delivery_report.py` 7、`test_delivery_interop.py` 2、`test_delivery_ledger.py` 8。
- 原有分布：需求层规则 7 项 + 冒烟 4 项；交付清单 11 项；编排层 `test_orchestration_plan.py`（9 例，含参数化）、`test_orchestration_engine.py`（7 项）、`test_orchestration_agent_executor.py`（7 项）、`test_orchestration_contracts.py`（8 项）。
- 目标：快测（unit）< 60 秒；CI 只跑不依赖真实模型的测试；每次缺陷修复先补一个会先失败、修复后通过的回归用例。
- 覆盖率：核心规则（聚类、校验、异议、评分、收敛、签署、追踪、计划校验、状态机、证据哈希、冻结测试、验收判定、RTM、复验差异）以“关键分支都有反例”为标准，不追求数字；新增代码优先补测试。

## 2. 测试分层

| 层 | 范围 | 工具/方式 | 运行时机 |
|---|---|---|---|
| L1 单元测试 | 纯规则函数、schema 校验、mock 输出 | `pytest`，无网络、无数据库；使用 `tests/requirement_helpers.py` 夹具 | 每次提交 / CI |
| L2 集成测试 | 模型调用 + SQLite + 临时目录；可用 mock 模型 | `pytest` + `tmp_path`；禁止真实 API | PR / CI |
| L3 端到端（离线） | 想法 → 需求规格全流程（mock） | 命令/脚本，固定输入，输出到临时目录 | 合并前 / 里程碑 |
| L4 交付复验（M3 起） | 导出包 → 干净临时目录 → 重跑测试/HTTP → 比对清单哈希 | 离线命令，不调用模型 | 交付前必须通过 |
| 手动验收 | 界面观感、真实模型演示、浏览器交互（若未自动化） | 清单 + 截图/日志，明确写“手动” | 里程碑 |

## 3. 测试原则

1. **确定性**：使用 mock 模型、临时目录与固定输入；不依赖时间、随机数和外网；`mock_reply` 同一输入输出稳定。
2. **隔离**：测试不写 `data/`，不读取真实 `.env`；需要环境变量时用 `monkeypatch` 设置并在结束时恢复。
3. **反例优先**：每个校验规则至少有一个“应该被拒绝”的用例（伪造引用、越权、重复、版本不匹配、证据无关等）。
4. **不许静默跳过**：跳过必须有平台/环境原因并记录；新增测试默认不允许 `skip`。
5. **真实调用单独标记**：需要真实模型的脚本放 `examples/` 或 `scripts/`，不进 CI；运行时记录模型名、调用数、token、耗时与未知用量。

## 4. 如何新增和运行测试

```bash
uv run pytest -q                         # 全部快测
uv run pytest tests/test_package_smoke.py -q
uv run ruff check .
```

- 测试文件命名 `tests/test_<主题>.py`；夹具放 `tests/requirement_helpers.py`（需求/编排）与 `tests/delivery_helpers.py`（交付验收最小示例项目），不要跨测试文件互相 import 测试模块；编排层使用 `tests/fixtures/todo-plan.json` 与临时目录/SQLite。
- 交付层测试要点：在 `tmp_path` 生成最小规格、交付目录、独立验收测试与变更包；命令用例必须用 `sys.executable`（不要写死 `python`）；HTTP 用例用 `{port}` 占位符自动分配端口；验收在临时副本执行，测试后断言交付目录清单未被改写。
- 需真实模型的步骤（`decompose`、`quality-decompose`、`agent-run`）只在测试中用 monkeypatch 替换 `request_json`；本地手工演示需配置 `.env`，不要写入 CI。
- 离线验证 CLI 子命令示例：`PYTHONPATH=src python -m se_agent.orchestration import-spec ...`、`validate`、`verify-handoff`。
- 用 `pytest.raises(ValueError, match="...")` 断言校验错误信息中的关键词。
- 缺陷回归用例的命名或注释写明对应 Issue/缺陷编号。

## 5. 验收用例（随里程碑补充）

| 编号 | 场景 | 步骤 | 预期 | 状态 |
|---|---|---|---|---|
| AC-01 | 包可导入与冒烟 | `pytest tests/test_package_smoke.py` | 4 项通过 | 已有 |
| AC-02 | 修订复核证据必须相关 | `pytest tests/test_review_provenance.py` | 无关证据被拒 | 已有 |
| AC-03 | 语义合并不丢验证计划/维度 | `pytest tests/test_semantic_integrity.py` | 合并正确且可序列化 | 已有 |
| AC-13 | 计划结构与失败路径校验 | `pytest tests/test_orchestration_plan.py` | 空/越界/冲突产物、未覆盖需求、循环依赖均被拒绝 | 已有 |
| AC-14 | 状态机并发与恢复 | `pytest tests/test_orchestration_engine.py` | 并发 `start` 仅一个成功；重启恢复 `running→failed`；暂停/恢复正确 | 已有 |
| AC-15 | 验收证据哈希与篡改拒绝 | `pytest tests/test_orchestration_engine.py` | 无证据/无说明/文件被改动均不得 `done` | 已有 |
| AC-16 | 执行 Agent 证据与失败留痕 | `pytest tests/test_orchestration_agent_executor.py` | 保存原始响应与 `evidence.json`；失败保留 raw/error；重试提示含上次退回原因；依赖产物经人工门禁传递 | 已有 |
| AC-17 | 规格/交接契约与离线校验 | `pytest tests/test_orchestration_contracts.py` | 契约校验、Markdown 适配不编造验收、交接包导出、篡改产物后 `inspect_handoff` 失败 | 已有 |
| AC-04 | mock 全流程产出规格（M0.2/M1） | 运行 `examples/demo_requirements.py`（待建） | 无网络产出 `DesignSpecification`，不调用真实 API | 规划 |
| AC-05 | 节点/运行台账（M1） | 重跑同一输入两次 | 记录节点、哈希、模型、状态；无伪造通过 | 规划 |
| AC-06 | 审批绑定哈希（M2） | 修改规格/计划后沿用旧批准 | 拒绝并提示版本不匹配 | 规划 |
| AC-07 | 独立测试冻结（M2） | 构建方尝试改测试文件 | 拒绝或要求重新审批 | 已有（`test_delivery_acceptance.py` 冻结文件改动/同名冲突被拒；`test_delivery_change_package.py` 重新审批记录历史） |
| AC-08 | RTM 覆盖（M2） | 删除某 P0 需求的测试 | 覆盖检查失败 | 已有（`test_delivery_rtm.py` 缺任务/缺测试/未通过/待验收缺口） |
| AC-09 | 干净目录复验（M3） | 导出包解压到全新临时目录并离线重跑 | 与验收结论一致；记录包哈希 | 已有（`test_delivery_verify.py`、`examples/demo_delivery.py`） |
| AC-10 | 验收后篡改（M3） | 修改任一交付文件后运行复验 | 失败并列出差异文件 | 已有（改文件/删除/新增/改清单/改冻结测试并重建清单/改验收记录，见 `test_delivery_verify.py`） |
| AC-11 | 修复循环不得改测试（M2/M3） | 构造需要修 bug 的场景 | 修改测试需审批；仅改代码可通过修复 | 部分（冻结测试哈希校验 + 重新审批已实现；自动修复循环属编码侧） |
| AC-12 | 零用例/空断言/跳过不算通过（M2） | 构造空测试、`assert True`、全跳过 | 判定失败或未验证，不得标记 passed | 部分（矩阵非空；pytest/unittest 0 通过或全跳过判失败；静态识别 `assert True` 未做） |
| AC-18 | 交付验收闭环离线演示（M2/M3） | `uv run python examples/demo_delivery.py --out data/delivery-demo` | 验收 6/6、RTM 6/6、复验通过、篡改后失败并指出差异 | 已有（CI 也运行无 `--out` 的临时目录版本） |
| AC-19 | 交付验收隔离与离线 | `test_delivery_acceptance.py` | 验收不改交付目录；子进程无模型密钥；超时与零通过判失败；zip 路径穿越/符号链接被拒 | 已有 |
| AC-20 | 交付证据报告（M2/M3） | `uv run python -m se_agent.delivery report ...` | 自包含 HTML 汇总冻结包/验收/RTM/复验；未提供的证据显示「未提供」；过期证据被拒；动态文本转义 | 已有（T4.1 降级实现，`test_delivery_report.py`） |
| AC-21 | 基准样例独立出题验收与导出包互操作（M3） | `examples/demo_campus_acceptance.py`、`test_delivery_interop.py` | 用基准规格与 C 线参考实现跑 6 例独立验收、RTM 6/6、复验通过、重建清单篡改被拦截；C/D 两套导出包共用清单且哈希变化如实报错 | 已有 |
| AC-22 | 验收执行环境隔离与证据链一致性 | `test_delivery_acceptance.py`（2 项）、`test_delivery_report.py`（2 项）、`test_delivery_verify.py`（2 项） | 宿主 Python 路径/用户站点包/代理/凭据不泄漏、本机 HTTP 不走代理；伪造类型/版本与旧变更包的验收/复验证据被拒 | 已有 |
| AC-23 | 统一运行台账下游桥接（FR-30） | `test_delivery_ledger.py`、CLI `ledger`、`demo_campus_acceptance.py` 的 `ledger_checks.json` | 验收/复验结论映射为 `record_check` 参数、双节点登记、伪造证据被拒、台账接口未就绪明确报错不静默跳过 | 已有（真实 Workflow/Store 登记与返工失效已验证） |

## 6. 缺陷分级

| 级别 | 定义 | 处理要求 |
|---|---|---|
| S1 阻塞 | 数据损坏、密钥泄漏、安全问题、主流程完全不可用 | 立即停止合并，24 小时内修复并补回归测试 |
| S2 严重 | 验收/审批/哈希等门禁失效，或错误标记“通过” | 合并前必须修复，补反例测试 |
| S3 一般 | 非核心功能错误、体验问题、错误提示不清 | 当次迭代内修复 |
| S4 轻微 | 文案、样式、重构建议 | 排入待办，可延后 |

## 7. 发布/演示前检查清单

- [ ] `uv run ruff check .` 无问题
- [ ] `uv run pytest -q` 全绿，记录用例数
- [ ] 离线演示脚本从干净目录可复现（无 `.env` 也能跑 mock）
- [ ] 真实模型演示单独记录：模型、调用次数、耗时、产物哈希、失败/跳过项
- [ ] 已知限制与未验证项写入 README 或演示文档，不用默认值伪装
- [ ] 工作区干净：无 `.env`、`data/`、临时输出被提交
