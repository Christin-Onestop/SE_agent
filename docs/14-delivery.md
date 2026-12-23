# 交付与独立验收（D 线）

> 更新：2026-12-23。实现位于 `src/se_agent/delivery/`，覆盖 T2.4、T2.5、T2.6、T3.2–T3.3、
> T3.4 下游侧可选桥接与 T4.1（命令行 + HTML 证据报告降级实现）；
> 对应需求 FR-24–FR-29 与测试计划 AC-07–AC-12。上游规格/计划与交接契约见
> [04-contracts.md](04-contracts.md)、[12-handoff-contract.md](12-handoff-contract.md)。

## 1. 定位与边界

D 线负责「项目实现 · 验收」：**不生成业务代码，也不修改构建方代码**，只回答两个问题：

1. 交付的东西是否满足规格验收条件？（独立验收 + RTM）
2. 验收通过的那份东西，和现在交付的是不是同一版？（清单哈希 + 干净目录复验）

约束：

- `delivery/` 只依赖标准库与同层模块，**不导入** `orchestration/`、`requirements/`、`core/`；
  上游数据一律通过契约 JSON 文件（规格、任务计划、交接包）与文件系统读取。
- 测试与验收全程离线：不调用模型、不读取 `.env`；验收子进程会剔除 `DEEPSEEK_API_KEY`、
  `OPENAI_API_KEY`、`MODEL_API_KEY` 等模型配置与凭据变量，`PYTHONPATH`、`PYTHONHOME`、
  `VIRTUAL_ENV` 等宿主 Python 路径，`*_PROXY` 代理变量；并固定 `PYTHONNOUSERSITE=1`、
  `PYTHONHASHSEED=0`、`NO_PROXY=127.0.0.1,localhost,::1`，使同一交付包在不同机器上
  得到可复现的验收结论（NFR-01/NFR-05/NFR-09）。
- 所有校验 fail-closed：缺失、哈希不一致、零通过、全跳过都不会被记为 `passed`（NFR-03/NFR-04）。

## 2. 模块地图

| 模块 | 职责 | 关键函数/对象 |
|---|---|---|
| `manifest.py` | 交付清单：逐文件 SHA-256 与根哈希（C 线已完成 T2.3） | `build_manifest`、`verify_manifest`、`ManifestError` |
| `common.py` | 规范化 JSON 哈希、相对路径校验、JSON 写出 | `content_hash`、`sha256_file`、`safe_relative` |
| `spec.py` | 规格规范化（原生 `DesignSpecification` 或契约 0.1）、`spec.md` 渲染 | `normalize_spec`、`read_spec`、`render_spec_markdown` |
| `test_matrix.py` | 冻结测试矩阵：用例、冻结文件、`matrix_hash`、`test.md` | `build_test_matrix`、`load_test_matrix`、`generate_cases`、`render_test_markdown` |
| `change_package.py` | 冻结变更包：规格 + 测试矩阵 + 独立验收测试；重新审批 | `create_package`、`load_package`、`reapprove_package` |
| `acceptance.py` | 独立验收：隔离副本执行 command / http / manual 用例 | `run_acceptance`、`judge_command_output`、`AcceptanceError` |
| `rtm.py` | 需求追踪矩阵：需求 → 模块 → 任务 → 用例 → 证据 | `build_rtm`、`render_rtm_markdown`、`RTMError` |
| `verify.py` | 导出 zip、干净目录解压复验、篡改差异与结论比对 | `export_package`、`verify_package`、`VerificationError` |
| `report.py` | 交付证据报告：汇总冻结包/验收/RTM/复验为自包含 HTML | `collect_report`、`render_evidence_html`、`write_report_html` |
| `ledger.py` | 统一运行台账可选桥接（T3.4 下游侧）：验收/复验结论 → `Workflow.record_check` 参数 | `acceptance_check_args`、`verification_check_args`、`record_checks`、`LedgerError` |
| `cli.py` / `__main__.py` | 命令行入口 `python -m se_agent.delivery` | `main` |

## 3. 冻结测试矩阵与规格变更包（FR-25/FR-27）

### 3.1 `test_matrix.json`（`artifact_type="delivery_test_plan"`）

```json
{
  "test_plan_version": "0.1",
  "artifact_type": "delivery_test_plan",
  "spec_ref": {"spec_id": "DS-...", "spec_hash": "sha256:..."},
  "approved_by": "D",
  "cases": [
    {
      "id": "TC-001", "requirement_ids": ["R-001"], "title": "接口返回非空数组",
      "kind": "http", "start_command": ["python", "server.py", "{port}"],
      "url": "http://127.0.0.1:{port}/api/spaces", "method": "GET",
      "expect_status": 200, "expect_json": "array_non_empty",
      "required_fields": ["id", "name"], "timeout_seconds": 10,
      "startup_timeout_seconds": 15
    },
    {
      "id": "TC-002", "requirement_ids": ["R-002"], "title": "关键词筛选",
      "kind": "command", "command": ["python", "-m", "pytest", "tests/acceptance", "-q"],
      "timeout_seconds": 60
    },
    {
      "id": "TC-003", "requirement_ids": ["R-003"], "title": "页面提示文案",
      "kind": "manual", "instructions": "人工核验页面是否显示错误提示。"
    }
  ],
  "frozen_files": {"tests/test_builder.py": "sha256:..."},
  "matrix_hash": "sha256:..."
}
```

规则：

- 用例编号 `TC-001` 起、唯一；`requirement_ids` 必须指向规格中存在的需求；
  空列表、未知字段（如拼错的 `expect_stauts`）、非只读 HTTP 方法都会被拒绝。
- 三种用例：
  - `command`：按 argv 数组执行（不经 shell）；退出码 0 且通过输出判定才算通过。
    `pytest` 用例要求输出 `N passed` 且 `N ≥ 1`（`no tests ran` / `collected 0 items` / 全跳过失败）；
    `unittest` 用例要求有效测试数 ≥ 1（`Ran N` 减 `skipped=`）。
  - `http`：在交付目录副本中启动 `start_command`（`{port}` 自动分配空闲端口），
    等待 `url` 就绪并 GET；校验状态码、JSON 形状（`array_non_empty`/`object`/`any`）与
    `required_fields` 存在且非空（字符串去空白后不能为空）；结束时终止服务进程。
  - `manual`：人工项，自动验收记为 `not_run`，**不计为通过**。
- `frozen_files`：交付目录内由冻结流程保护的测试文件（路径相对交付目录），
  验收与复验时按 SHA-256 核对；不匹配直接拒绝并提示重新审批。
- 命令与启动命令支持可移植占位符：`{python}` 解析为当前 `sys.executable`，`{port}` 解析为
  自动分配的空闲端口；冻结矩阵不绑定某台机器的解释器绝对路径（Windows/Ubuntu/CI 可复用）。
- `matrix_hash = content_hash(去掉 matrix_hash 后的矩阵)`；规格内容哈希变化后矩阵立即失效。
- `test.md` 是矩阵的人读版本（用例表 + 冻结文件表 + 哈希），与矩阵一同冻结。

### 3.2 变更包目录（`freeze` 产物）

```text
change_package/
├── change_package.json      # 清单：spec_ref、matrix_hash、approved_by、files、revisions、package_hash
├── spec.json / spec.md      # 冻结规格（原文 JSON + 人读 Markdown）
├── test_matrix.json / test.md
└── tests/...                # D 独立编写的验收测试（命令用例引用 tests/...）
```

- `change_package.json` 的 `package_hash` 覆盖清单全部字段；任意外层字段、审批人、
  文件哈希或包内文件被改动、删除，或加入未登记文件，`load_package` 均拒绝。
- 独立验收时把包内 `tests/` 叠加到交付目录的隔离副本（同名文件内容不同则直接拒绝），
  因此构建方无法通过修改目录内测试来影响验收结论。
- 实现阶段若要修改测试：构造新矩阵 → `reapprove` 生成新包，包内 `revisions` 记录
  `previous_matrix_hash`、`new_matrix_hash`、`approver`、`reason`；原包保留不被覆盖。
  规格变更时旧矩阵因 `spec_hash` 不一致无法重新审批，必须按新规格重新冻结。
- 变更包同时充当 FR-27 的「规格变更包」：`spec` 与 `test` 一起冻结，测试矩阵是独立产物。

## 4. 独立验收（FR-25）

`run_acceptance(target, package, output_dir=...)` 流程：

1. 校验变更包完整性与矩阵合法性；校验交付目录 `manifest.json`；核对 `frozen_files`。
2. 拒绝符号链接；把交付目录复制到临时工作副本（不修改交付目录），叠加包内 `tests/`。
3. 用去除模型密钥/宿主 Python 路径/代理的隔离环境逐条执行用例（含 `{python}`、`{port}`
   可移植占位符），不继承宿主机已安装的包。
4. 写出 `acceptance.json` 与 `logs/<TC>.log`（完整输出；报告内输出截断到 6000 字符）。

验收记录：

```json
{
  "acceptance_version": "0.1", "artifact_type": "delivery_acceptance",
  "status": "passed | failed | unverified",
  "complete": true,
  "spec_ref": {"spec_id": "...", "spec_hash": "..."},
  "matrix_hash": "sha256:...", "package_hash": "sha256:...",
  "target_manifest_root_hash": "sha256:...",
  "summary": {"total": 6, "passed": 6, "failed": 0, "not_run": 0},
  "cases": [{"id": "TC-001", "status": "passed", "reason": "", "exit_code": 0, "...": "..."}],
  "started_at": "...", "finished_at": "..."
}
```

- `complete = total > 0 且全部 passed`；有 `failed` 时 `status="failed"`，仅有 `not_run`
  （例如只含人工项）时 `status="unverified"`，两者都 `complete=false`。
- 前置条件不满足（清单失败、冻结文件被改动、包被篡改、符号链接等）直接抛
  `AcceptanceError`/`PackageError`，不会产出通过结论。

## 5. 需求追踪矩阵 RTM（FR-26）

输入规格、任务计划（原始计划用 `requirements`，交接计划契约用 `requirement_ids`）、
测试矩阵与可选验收记录；输出 `rtm.json` 与 `rtm.md`。

- 每行需求列出：模块、承接任务、验收用例、逐用例证据状态、状态与缺口说明。
- 状态优先级：`missing_task`（无任务）→ `missing_test`（无测试）→ `failed`（有用例失败）
  → `verified`（全部用例通过）→ `not_run`（其余，含人工项/尚无验收记录）。
- P0 定义为 `priority == "Must"`；`summary.p0_complete` 要求全部 P0 已验收；
  `complete` 要求全部需求已验收。任何缺口写入 `gaps` 并以非零退出码结束 CLI。
- 验收记录的 `matrix_hash` 必须与当前矩阵一致，否则拒绝合并（防止拿旧结论充数）。
- 删除某 P0 测试或某测试未执行时，RTM 明确显示缺口，不会显示为已验收（AC-08）。

## 6. 干净目录复验与篡改拦截（FR-28/FR-29）

`export` 先校验 `manifest.json` 再打确定性 zip（固定时间戳与排序）；`verify` 在全新临时目录：

1. 安全解压（拒绝绝对路径、`..`、反斜杠、盘符、重复条目、符号链接）。
2. 对照 `manifest.json` 逐文件核对，差异列表区分 `modified` / `missing` / `extra`
   以及 `manifest_tampered`（根哈希被改）/ `manifest_invalid`。
3. 核对冻结文件哈希（即使构建方重建了自洽的清单，冻结测试被改仍会失败）。
4. 清单或冻结文件失败时**不执行被篡改代码**，直接给出失败原因。
5. 否则按冻结矩阵重跑独立验收，并与原始 `acceptance.json` 逐项比对：
   `matrix_hash`、`target_manifest_root_hash`、逐用例状态、`complete`。
6. 输出 `verification.json`（`ok` 及 `errors`/`manifest.differences`/`acceptance`/
   `recorded_acceptance`）；CLI 通过返回 0，失败返回 1。

篡改反例（`tests/test_delivery_verify.py`）：改一个交付文件、删文件、加文件、改清单根哈希、
改冻结测试后重建清单、改验收记录、改交付代码后重跑失败、篡改变更包、zip 路径穿越/符号链接。

## 7. 命令行

`python -m se_agent.delivery`（`uv run python -m se_agent.delivery --help`）：

```bash
# 1) 生成测试矩阵（可用 --cases 指定用例 JSON，或 --runtime 自动生成草稿）
uv run python -m se_agent.delivery build-matrix \
  --spec examples/specs/campus-study-design.json \
  --cases data/cases.json --approved-by D --output data/test-matrix.json

# 2) 冻结变更包（--tests-dir 内容复制到包内 tests/）
uv run python -m se_agent.delivery freeze \
  --spec examples/specs/campus-study-design.json --matrix data/test-matrix.json \
  --tests-dir data/acceptance-tests --approved-by D --out data/change-package

# 3) 独立验收
uv run python -m se_agent.delivery accept \
  --target data/delivery --package data/change-package --out data/acceptance-report

# 4) 生成 RTM
uv run python -m se_agent.delivery rtm \
  --package data/change-package --plan data/plan.json \
  --acceptance data/acceptance-report/acceptance.json --out-dir data/rtm

# 5) 导出交付包与干净目录复验
uv run python -m se_agent.delivery export --target data/delivery --output data/delivery.zip
uv run python -m se_agent.delivery verify \
  --zip data/delivery.zip --package data/change-package \
  --acceptance data/acceptance-report/acceptance.json --out data/verify-report

# 6) 测试变更后重新审批
uv run python -m se_agent.delivery reapprove \
  --package data/change-package --matrix data/test-matrix-v2.json \
  --approved-by A --reason "补充边界用例" --out data/change-package-v2

# 7) 汇总证据报告（T4.1 降级实现；--json 可同时输出机器可读报告）
uv run python -m se_agent.delivery report --package data/change-package \
  --acceptance data/acceptance-report/acceptance.json \
  --rtm data/rtm/rtm.json --verification data/verify-report/verification.json \
  --out data/report.html --json data/report.json

# 8) 把独立验收/复验结论登记到统一运行台账（需 B 线台账接口已合入）
uv run python -m se_agent.delivery ledger \
  --receipt data/approved-plan.json --plan \
  --acceptance data/acceptance-report/acceptance.json \
  --verification data/verify-report/verification.json
```

退出码：`0` 通过/完整；`1` 验收未完成、RTM 有缺口或复验失败；`2` 输入或校验错误。
`report` 只展示证据、不改变门禁结论：证据链不完整时仍返回 0，但 HTML/JSON 中如实标记。

### 7.1 证据报告（`report.py`）

`collect_report(package, acceptance=..., rtm=..., verification=...)` 先经 `load_package`
复核冻结包，再校验三类证据的 `matrix_hash`、产物类型与绑定字段（验收 `package_hash`、
复验 `change_package_hash`）是否与当前冻结变更包一致（不一致直接报错，不展示过期证据）。
`render_evidence_html` 输出自包含 HTML：结论卡片、冻结测试矩阵（用例与冻结文件哈希）、
逐用例验收结果、RTM 覆盖与缺口、复验差异与记录比对。未提供的证据显示「未提供」，
不计为通过；所有动态文本转义，页面不加载外部资源、不执行脚本。

离线完整演示（不使用模型）：

```bash
uv run python examples/demo_delivery.py --out data/delivery-demo
uv run python examples/demo_campus_acceptance.py --out data/campus-acceptance
uv run python examples/demo_campus_acceptance.py --json   # CI 用：临时目录 + 单行运行记录
```

- `demo_delivery.py` 用最小示例项目验证交付层本身：6 项独立验收通过 → RTM 6/6（P0 5/5）
  → 干净复验通过 → 篡改 `spaces.py` 后失败并指出 `modified spaces.py`。
- `demo_campus_acceptance.py` 用全组基准规格 `campus-study-design.json` 与 C 线参考实现
  `examples/deliverables/campus-study/` 做**真实靶子**验收：D 独立出题 6 例（5 个 unittest
  命令用例 + 1 个 HTTP 用例，与 C 的自测不同源），并演示「改代码后重建清单」仍被
  独立验收与记录比对抓到；输出 `report.html`、`run_record.json` 与 `ledger_checks.json`。

与 C 线 `delivery/package.py`（T3.1 导出包骨架）的关系：`tests/test_delivery_interop.py`
验证 `extract_and_verify` 能复验 D 的 `export_package` zip；C 线 `package_zip` 的包也能被
`verify_package` 解压并跑通验收，但因新增 `package.json` 导致清单根哈希变化，
记录比对会如实报「根哈希不一致」，不静默放行。

### 7.2 统一运行台账对接（`ledger.py`，T3.4 下游侧）

B 线 `docs/15-run-ledger.md` 给出的下游接口是
`flow.record_check(receipt, node, *, passed, manifest_hash, evidence)`。D 线提供**可选桥接层**：

- `acceptance_check_args` / `verification_check_args` 是纯函数，把验收/复验报告映射为登记参数：
  `passed` 取自 `complete`/`ok`，`manifest_hash` 取自交付清单根哈希，`evidence` 是
  `acceptance.json#<matrix_hash>` / `verification.json#<matrix_hash>`（可附报告绝对路径）。
- 登记前校验证据的 `artifact_type`、版本与哈希字段，拒绝把「模型说通过」或伪造/过期证据写进台账；
  未通过的证据仍可如实登记为 `passed=false`。
- `record_checks(receipt, checks, flow=...)` 只在显式调用时惰性导入 `Workflow`；台账接口
  未合入的环境给出明确错误，**绝不静默跳过**。`delivery` 核心依赖方向不变（不导入 `orchestration`）。
- 命令行 `ledger` 支持 `--plan` 从批准版计划提取 `ledger_receipt`，或 `--receipt` 直接给凭据 JSON。

`examples/demo_campus_acceptance.py` 会输出 `ledger_checks.json`（两个节点的检查参数），
明确标注「登记需 B 线批准版计划的 `ledger_receipt`，演示不伪造审批凭据」。
`tests/test_delivery_ledger.py` 用可注入的 fake flow 覆盖参数映射、拒绝伪造证据、
双节点登记与「接口未就绪时明确报错」，因此 D 线测试不依赖 B 线分支是否合入 main。

> 当前状态：B 线台账已合入 main，`Workflow.record_check` 可用；`test_delivery_ledger.py` 用真实
> `Store`/`Workflow` 验证双节点登记、`event_key` 去重与 `invalidate` 后旧凭据被拒。真实登记仍由
> 持有 `ledger_receipt` 的批准版计划驱动，返工失效传播由 B 线 `Workflow.invalidate` 负责。

## 8. 需求与验收对应

| 需求 | 实现/测试 | 状态 |
|---|---|---|
| FR-24 整体交付清单哈希 | `manifest.py`（C 线）+ `test_delivery_manifest.py` | 已实现 |
| FR-25 独立验收 / 测试冻结 | `test_matrix.py`、`change_package.py`、`acceptance.py` + 对应测试 | 已实现 |
| FR-26 RTM 与覆盖校验 | `rtm.py` + `test_delivery_rtm.py` | 已实现 |
| FR-27 规格变更包与测试冻结 | `change_package.py`、`test.md`、`reapprove_package` + `test_delivery_change_package.py` | 已实现 |
| FR-28 干净目录复验 | `verify.py`、`examples/demo_delivery.py` + `test_delivery_verify.py` | 已实现 |
| FR-29 验收后篡改拦截 | `verify.py`（差异列表 + 不执行篡改代码）+ `test_delivery_verify.py` | 已实现 |
| FR-30 返工失效传播（下游侧） | `ledger.py` + CLI `ledger` + `test_delivery_ledger.py` | 桥接与真实登记已验证 |

测试计划验收项：

| 编号 | 场景 | 证据 |
|---|---|---|
| AC-07 | 独立测试冻结、构建方改测试被拒 | `test_delivery_acceptance.py::test_acceptance_rejects_modified_frozen_file_even_with_rebuilt_manifest`、`::test_acceptance_rejects_conflicting_frozen_acceptance_test_in_target`；`test_delivery_package.py::test_reapprove_records_history_and_requires_real_change` |
| AC-08 | RTM 覆盖缺口 | `test_delivery_rtm.py::test_rtm_reports_missing_task_and_missing_test`、`::test_rtm_reports_failed_and_pending_evidence` |
| AC-09 | 干净目录复验 | `test_delivery_verify.py::test_export_and_verify_clean_package_round_trip`、`examples/demo_delivery.py` |
| AC-10 | 验收后篡改 | `test_delivery_verify.py` 修改/缺失/新增/改清单/改冻结测试/改代码重建清单 共 6 项 |
| AC-11 | 修复循环不得改测试 | 部分：冻结测试文件哈希校验 + 重新审批；自动修复循环属编码侧 |
| AC-12 | 零用例/全跳过不算通过 | 矩阵非空校验；`test_acceptance.py::test_command_output_judgement_rejects_zero_or_skipped_tests`（10 组）；静态检测 `assert True` 未做 |
| AC-22 | 验收执行环境隔离与证据链一致性 | `test_delivery_acceptance.py`（宿主 Python 路径/代理/凭据不泄漏）、`test_delivery_report.py`、`test_delivery_verify.py`（旧包证据被拒） | 已有 |
| AC-23 | 台账可选桥接（FR-30） | `test_delivery_ledger.py`、`examples/demo_campus_acceptance.py` 产出 `ledger_checks.json` | 已有（真实 Workflow/Store 登记已验证） |

## 9. 当前边界与未做项

- **T4.1 已按 WBS 剪裁降级实现**：命令行 `report` + 自包含 HTML/JSON 证据报告，
  配合 `rtm.md`、`acceptance.json`、`verification.json`；未做交互式 Streamlit 页面与
  「一键复验按钮」（复验仍走 `verify` 子命令，避免把展示页写成新的判定入口）。
- **未做 T5.2 浏览器关键路径 smoke**（P2）：`manual` 用例只记录 `not_run`，不会被自动判定通过。
- **台账联动为可选桥接，不代写台账**：`ledger.py` 与 CLI `ledger`、8 项离线测试已就绪，
  真实登记需由持有 `ledger_receipt` 的批准版计划调用；规格/计划变更自动失效由 B 线
  `Workflow.invalidate` 负责，D 线只在验收完成后登记结论。
- **未静态识别空断言**（AC-12 部分）：目前只按命令输出与退出码判定 pytest/unittest 有效通过数；
  `assert True` 这类弱断言需人工评审或后续 AST 检查。
- 静态检查 `assert True` 在个别测试函数里用于夹具（如冻结文件内容），不作为验收结论。
