# examples

存放可复制的示例输入、演示脚本与期望输出说明。

已有示例规格（`examples/specs/`）：

- `campus-study-design.json`：**全组端到端开发基准样例**（原生 `DesignSpecification`，6 条需求、3 模块、2 接口）。已通过 `validate_spec` 与契约 0.1 转换校验，供 B（任务分解）、C（代码生成）、D（独立验收）统一使用；主题为“校园自习空间查询”，与交接契约 `12-handoff-contract.md` 中的示例一致。
- `arithmetic-design.json`：四则运算网页规格（迁自 assignment-2），任务编排审批页默认载入；
- `online-bookstore-srs-v0.1.md`：在线书店 SRS（11 条 Must 需求，带验收列），用于演示 Markdown 规格适配；
- `todo-example.md`：待办事项摘要（未带验收列），用于演示“缺少验收条件时必须报错”。

参考实现（`examples/deliverables/campus-study/`，C 线代码生成的“金标准靶子”）：

- 严格对照 `examples/specs/campus-study-design.json` 的 3 模块 / 2 接口 / 6 条验收条件；
- `data.py`（MOD-01 数据层，10 条模拟记录覆盖 3 楼宇 4 时段）、`server.py`（MOD-02 服务层，`http.server` 只读 `GET /api/spaces`）、`static/`（MOD-03 前端，列表 + 楼宇/时段筛选 + 关键词搜索）；
- 纯 Python 标准库 + 原生 HTML/CSS/JS，无外部依赖；`tests/test_campus_study_reference.py` 离线验证（6 例）；
- `manifest.json` 由 `delivery.manifest.build_manifest` 生成，供 D 独立验收复验比对。

```bash
# 启动参考实现（127.0.0.1:8000）
cd examples/deliverables/campus-study
python server.py

# 离线验证
uv run pytest tests/test_campus_study_reference.py -q
```

工具循环编码（`delivery/coder.py`，T5.1）：核心是「读代码 → 补丁 → 跑测试 → 校验」循环，
模型函数由调用方注入（测试用 mock），循环调度与补丁路径校验为纯规则、可离线测试。

```python
from se_agent.delivery.coder import tool_loop

def patch_fn(prompt: str) -> dict:
    # 实际接入模型时，把 prompt 交给模型，返回 {"files": {"path": "text"}, "summary": "..."}
    return {"files": {"flag.txt": "ok"}, "summary": "补上文件"}

result = tool_loop(
    Path("some_project"),
    patch_fn=patch_fn,
    test_command=["uv", "run", "pytest", "-q"],
    initial_prompt="让测试通过",
)
assert result["passed"] is True
```

- 补丁路径严格校验（拒绝绝对路径、`..`、反斜杠、盘符），越界即 fail-closed；
- 测试失败输出会回传给下一次 ``patch_fn``，供模型针对性修复；
- 达到 ``max_iterations`` 仍失败时如实返回，不伪造通过。

端到端预演脚本（`examples/e2e_dry_run.py`，T4.2 骨架）：

把「规格 → 计划 → 生成代码 → 跑测试 → 出清单 → 验收」整条链路串成一条命令，离线
可完整跑通（不调模型、不读密钥），用于证明链路逻辑闭环、也为真实端到端备好骨架。

```bash
uv run python examples/e2e_dry_run.py          # 输出到 examples/_e2e_out/
uv run python examples/e2e_dry_run.py --json   # 单行 JSON 运行记录
```

演示闭环：准备缺文件的工作目录 → 注入自定位测试（模拟“冻结的 test.md → 测试代码”）
→ `tool_loop` 补丁生成代码 → `build_manifest` 出清单 → `verify_manifest` 复验。运行记录
`run_record.json` 如实记录每步耗时、token（mock 标记 `simulated`）与产物根哈希。

**升级为真实端到端（T4.2）只需替换两处**：把 `patch_fn` 换成 `ModelRunner.run(
phase="project_patch", ...)` 或 `orchestration.agent.request_json(...)` 的包装，把
`test_command` 换成对生成目录自身测试的命令。详见脚本 docstring。

导出包与复验（`delivery/package.py`，T3.1 骨架）：把交付目录固化成交付物清单 +
ZIP，供干净目录复验与篡改拦截（T3.2/T3.3，归 D）。

```python
from se_agent.delivery.package import package_directory, package_zip, extract_and_verify

package_directory("examples/deliverables/campus-study", "out/pkg")   # 目录导出包
package_zip("examples/deliverables/campus-study", "out/deliver.zip") # ZIP 导出包
extract_and_verify("out/deliver.zip", "out/extracted")                # 解压 + 复验清单
```

- 导出包含 `manifest.json`（逐文件 SHA-256 + 根哈希）与 `package.json`（来源元信息）；
- 解压复验重算清单，任何篡改（改/增/删文件、改清单）都会被拒绝。

D 线交付验收演示（离线、不调模型、不读密钥）：

```bash
# 最小示例项目：冻结测试 → 独立验收 → RTM → 导出 → 干净目录复验 → 篡改拦截
uv run python examples/demo_delivery.py --out data/delivery-demo

# 基准样例实战：用 campus-study-design.json 与 C 线参考实现做独立出题验收
uv run python examples/demo_campus_acceptance.py --out data/campus-acceptance
uv run python examples/demo_campus_acceptance.py --json   # 单行运行记录（CI 用）
```

- `demo_campus_acceptance.py` 的 6 个用例（5 个 D 独立 unittest 命令用例 + 1 个真实 HTTP 用例）
  从基准规格的验收条件推导，与 C 的 `tests/test_campus_study_reference.py` 不同源；
- 演示覆盖「改代码后重建清单」的篡改反例：清单自洽也不能掩盖验收与记录比对失败；
- 产物含 `test_matrix.json`、`plan.json`、`change_package/`、`acceptance/`、`rtm.json`/`rtm.md`、
  `delivery.zip`、`verify/verification.json`、`tamper/`、`report.html`、`run_record.json` 与
  `ledger_checks.json`（B 线台账 `record_check` 的两个节点参数，不伪造审批凭据）；
- `report.html` 由 `python -m se_agent.delivery report` 同款逻辑生成（T4.1 降级实现），
  自包含、无外部资源，未提供的证据显示「未提供」，说明见 [14-delivery.md](../docs/14-delivery.md)。

分步命令行（`build-matrix` / `freeze` / `accept` / `rtm` / `export` / `verify` / `reapprove` /
`report` / `ledger`）见 `python -m se_agent.delivery --help` 与文档第 7 节。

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
