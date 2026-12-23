# 交接契约（draft 0.1）

> 改编自 `assignment-2/docs/接口契约-作业1到作业3-v0.1-draft.md`，路径与项目名已按 `SE_agent` 更新。JSON Schema 见 `contracts/design_spec.schema.json` 与 `contracts/orchestration_handoff.schema.json`；实现见 `src/se_agent/orchestration/contracts.py`。

## 1. 设计原则

1. **JSON 作为契约，文件作为产物**：规格、计划、状态、证据用 JSON；代码/网页仍是普通文件，`manifest.json` 建立索引和 SHA-256。
2. **不依赖上游内部格式**：编排层接受契约 0.1 JSON；也接受需求层原生 `DesignSpecification`（`title`/`overview`/`requirements`/`modules`/`interfaces`/`constraints`/`assumptions`）并由 `parse_design_spec` 转换为契约 0.1。Markdown 仅在带验收条件时可解析，解析失败明确报错，不猜测。
3. **稳定编号**：`R-xxx`、`MOD-xx`、`IF-xxx`、`T-xxx`；各层不重新发明编号。
4. **哈希绑定版本**：`content_hash`（规格）、`plan_hash`（计划）、artifact `sha256`（产物）用于判断“是不是同一版”。
5. **包内只写相对路径**：不写绝对路径、密钥、`.env`、个人敏感信息。

## 2. 需求层 → 编排层：设计规格 JSON

> 完整可运行的开发基准样例见 `examples/specs/campus-study-design.json`（原生 `DesignSpecification`，
> 6 条需求、3 模块、2 接口，已通过 `validate_spec` 与契约 0.1 转换校验）。

最小结构：

```json
{
  "schema_version": "0.1",
  "project": { "project_id": "campus-study", "project_name": "校园自习空间查询" },
  "spec": { "spec_id": "DS-001", "spec_version": 1, "title": "..." },
  "requirements": [
    {
      "id": "R-001",
      "priority": "Must",
      "description": "展示模拟自习空间列表",
      "acceptance": "列表包含编号、名称、楼宇、来源和更新时间"
    }
  ],
  "constraints": ["只使用模拟数据"]
}
```

可选：`modules[]`（含 `requirement_ids`）、`interfaces[]`（`consumer`/`provider` 必须是已有模块，`provider` 可为 `null`）、`assumptions[]`、`extensions{}`。

校验与规范化规则（`validate_design_spec`）：

- `schema_version` 必须为 `0.1`；`project.project_id/project_name`、`spec.spec_id/title`、`spec.spec_version>=1` 必填；
- 需求编号符合 `^[A-Za-z][A-Za-z0-9_-]{0,39}$` 且唯一（Markdown 适配器只识别 `R-001` 形式）；
- `priority ∈ Must|Should|Could`；`description`、`acceptance` 非空；`constraints` 为非空字符串数组；
- 模块/接口引用必须存在；`spec.content_hash` 由去掉 `schema_version` 与旧 `content_hash` 后的内容规范化 JSON 计算（`sha256:<hex>`）；
- 原生 `DesignSpecification` 经 Pydantic 校验 + `validate_spec` 后转换为 `project-<hash16>` / `DS-<hash16>` 并保留 `overview` 到 `extensions.overview`。

Markdown 适配（`design_spec_from_markdown`）：

- 只识别 `| R-001 | 描述 | Must | 验收条件 |` 表格或 `- R-001 ... 验收：...` 列表；
- 缺少验收条件报错；缺少“约束/非功能”章节报错；不自动补写验收或约束。

## 3. 编排层 → 下游：交接包

目录（`export-handoff` 生成）：

```text
handoff/
  manifest.json      # 唯一入口，校验通过才可信
  spec.json          # 规范化设计规格副本（含 content_hash）
  plan.json          # 任务计划契约（含 plan_hash）
  execution.json     # 运行状态、尝试次数、证据、验收人、事件
  artifacts/         # artifacts/<task_id>/attempt-<n>/<outputs 文件 + evidence.json>
  reports/summary.md
```

`manifest.json` 字段：`schema_version`、`artifact_type="orchestration_handoff"`、`produced_by`、`produced_at`、`project`、`input_ref`（`spec_id`/`spec_version`/`content_hash`）、`files`（`spec`/`plan`/`execution`/`artifacts_dir`/`reports_dir`）、`handoff`（`target`/`ready`/`notes`）。`ready=true` 当且仅当所有任务状态为 `done`。

`plan.json` 任务卡字段（`plan_contract` 兼容映射）：`id`、`name`、`type`、`owner`、`priority`、`module_ids`、`requirement_ids`、`depends_on`、`inputs`、`expected_artefacts`（来自 `outputs`）、`done_criteria`（来自 `acceptance`）、`verification`、`estimate_days`、`task_version`；整体 `plan_hash = content_hash(去掉 plan_hash 后的内容)`。

`execution.json`：`run_id`、`run_status ∈ completed|partial|running|not_started`、`tasks.<T-id>`（`status`、`attempts`、`artefacts[{path,sha256,kind}]`、`evidence`、`accepted_by`、`accepted_at`、`failure_reason`）、`events[]`、`blockages[]`、`change_requests[]`。

离线校验（`verify-handoff` / `inspect_handoff`）核对：manifest 结构；`spec` 与 manifest `input_ref` 一致；`plan_hash` 可复算；任务集合一致且需求全覆盖；每个 artifact 位于 `artifacts/` 内且 SHA-256 匹配；`ready=true` 时每个任务都已人工验收且有产物/证据。任何哈希不匹配或缺少人工验收都会失败。

## 4. 版本兼容

- `schema_version` / `CONTRACT_VERSION` 使用 `major.minor`；新增可选字段 → minor；删除/改语义/改必填 → major；
- 未知扩展字段放 `extensions`；下游拒绝未知 major，忽略未知 `extensions`；
- JSON 使用 UTF-8、无 BOM、ISO 8601 时间、`sha256:` 前缀；
- 当前 0.1 契约保留 `produced_by="homework2"` 与 `handoff.target="homework3"` 两个常量，仅为兼容既有 JSON Schema；改名需按 major 变更处理并写 ADR。

## 5. 当前实现状态

| 能力 | 入口 | 状态 |
|---|---|---|
| 规格导入与 Markdown 适配 | `import-spec` / `load_design_spec` | 已实现（离线测试覆盖） |
| 计划契约映射与 `plan_hash` | `plan_contract` | 已实现 |
| 交接包导出 | `export-handoff` | 已实现（离线测试覆盖） |
| 交接包离线校验 | `verify-handoff` / `inspect_handoff` | 已实现（含篡改反例） |
| 作业1 最终输出字段 | 需求层 `DesignSpecification` | 已由 `parse_design_spec` 原生兼容；契约 0.1 适配器仅在编排层使用 |
| 下游真正读取交接包 | `delivery` 层 | 已实现（`delivery/spec.py` 读取原生规格或契约 0.1 规格；独立验收/RTM/复验消费规格、计划、清单与文件，不导入编排层） |
| 独立验收结果文件 | `delivery accept` → `acceptance.json` | 已实现，作为独立文件保存（不塞进 0.1 交接包，保持 0.1 兼容）；RTM 与复验比对使用它，见 [14-delivery.md](14-delivery.md) |

## 6. 待确认问题

1. 下游验收层是否需要 `execution.json` 之外的独立测试结果文件（例如 `acceptance/results.json`）？
   **已确认（2026-12-17）**：需要，已由交付层 `acceptance.json` 承担，并配套冻结变更包 `change_package.json` 与 `verification.json`；不改变 0.1 交接包结构。
2. `plan.json` 的 `owner`/`module_ids`/`verification` 是否要升级为必填（当前缺省由 `type` 推断）？
3. 0.1 契约中的 `produced_by` / `target` 常量是否在下一版本改名为 `se_agent` / `acceptance`？
