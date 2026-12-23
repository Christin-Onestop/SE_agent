"""阶段桥接：把既有三层能力接入 Pipeline，不重复实现业务规则。

三个阶段与既有层的对应：

- ``requirements``：需求生成（A 线）。接收 ``idea`` 或 ``spec``，
  载入/校验设计规格（``DesignSpecification``），产出可交给编排层的规格。
- ``orchestration``：任务编排（B 线）。对规格做任务分解与计划校验
  （``quality_decompose`` / ``validate_plan``），产出带依赖与验收条件的任务计划。
- ``delivery``：交付验收（C/D 线）。对交付目录跑清单、冻结矩阵与验收，
  产出可复验的交付包。

每个阶段的 ``run`` 都返回 ``{"summary": {...}, "checks": [...], ...}``，
门禁据此判定能否进入下一阶段。所有校验结论都会写进证据链，不静默覆盖。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from se_agent.delivery.manifest import build_manifest, verify_manifest
from se_agent.orchestration.contracts import (
    ContractError,
    load_design_spec,
    parse_design_spec,
    validate_design_spec,
)
from se_agent.orchestration.plan import PlanError, load_plan, validate_plan

from .gates import GateResult, Stage

# ---------------------------------------------------------------------------
# requirements 阶段：需求生成（A → B 交接）
# ---------------------------------------------------------------------------

def requirements_run(context: dict[str, Any]) -> dict[str, Any]:
    """载入、校验或论证生成设计规格，产出可交接的规格字典。

    输入（context 中）：
    - ``spec``：规格 JSON 字符串 / 对象，或
    - ``spec_path``：磁盘上的规格文件路径，或
    - ``idea``：一句话想法（无现成规格时，由需求论证引擎生成规格）。

    从 ``idea`` 论证时，引擎走「frame → 多角色发散/批判 → 评分/选择 → 签核 →
    设计规格」的最小闭环；``mode="mock"`` 下可离线跑通，真实模型需配置密钥。
    """
    spec = context.get("spec")
    spec_path = context.get("spec_path")
    idea = context.get("idea", "")

    if spec_path:
        data = load_design_spec(spec_path)
    elif spec:
        if isinstance(spec, dict):
            data = validate_design_spec(spec)
        else:
            data = parse_design_spec(spec)
    elif idea:
        # 无现成规格，但有想法：调用需求论证引擎从 idea 生成规格。
        from se_agent.pipeline.requirements_engine import RequirementsEngine

        data_dir = context.get("data_dir", "data")
        engine = RequirementsEngine(data_dir)
        outcome = engine.run(idea)
        spec_obj = outcome["spec"]
        data = parse_design_spec(
            json.dumps(spec_obj.model_dump(mode="json"), ensure_ascii=False)
        )
        data["_engine_run_id"] = outcome["run_id"]
    else:
        # 既无规格也无想法：交由门禁判定是否可继续。
        return {
            "summary": {"spec_id": None, "title": None, "requirements": 0,
                        "note": "未提供设计规格，也未提供想法"},
            "spec": None,
            "checks": [],
        }

    summary = {
        "spec_id": data.get("spec", {}).get("spec_id"),
        "title": data.get("spec", {}).get("title"),
        "requirements": len(data.get("requirements", [])),
        "modules": len(data.get("modules", [])),
    }
    if data.get("_engine_run_id"):
        summary["generated_from_idea"] = data["_engine_run_id"]
    return {"summary": summary, "spec": data, "checks": []}


def requirements_gate(context: dict[str, Any], result: dict[str, Any]) -> GateResult:
    spec = result.get("spec")
    if spec is None:
        return GateResult.blocked("缺少可交接的设计规格（请提供 spec / spec_path 或 idea）")
    try:
        validate_design_spec(spec)
    except ContractError as exc:
        return GateResult.blocked(f"设计规格校验失败：{exc}")
    return GateResult.ok("设计规格有效，可进入任务编排")


# ---------------------------------------------------------------------------
# orchestration 阶段：任务编排（B 线）
# ---------------------------------------------------------------------------

def orchestration_run(context: dict[str, Any]) -> dict[str, Any]:
    """对规格做任务分解与计划校验。

    输入：context 中的 ``plan``（计划对象/文件路径）或 ``plan_json``（计划 JSON 字符串）。
    若未提供计划，则调用 ``quality_decompose`` 由模型分解（需要模型配置）。
    """
    plan = context.get("plan")
    plan_path = context.get("plan_path")
    plan_json = context.get("plan_json")

    if plan_path:
        data = load_plan(plan_path)
    elif plan is not None:
        data = plan if isinstance(plan, dict) else json.loads(plan)
    elif plan_json:
        data = json.loads(plan_json)
    else:
        # 尝试从上一阶段交接的规格做模型分解（需要 LLM；未配置则如实报错）。
        spec = context.get("results", {}).get("requirements", {}).get("spec")
        if spec is None:
            raise ValueError("缺少任务计划，且无规格可分解")
        from se_agent.orchestration.quality import quality_decompose

        outcome = quality_decompose(json.dumps(spec, ensure_ascii=False))
        data = outcome["plan"]

    validate_plan(data)
    summary = {
        "plan_id": data.get("plan_id"),
        "tasks": len(data.get("tasks", [])),
        "requirements": len(data.get("requirement_ids", [])),
    }
    return {"summary": summary, "plan": data, "checks": []}


def orchestration_gate(context: dict[str, Any], result: dict[str, Any]) -> GateResult:
    plan = result.get("plan")
    if plan is None:
        return GateResult.blocked("缺少可交接的任务计划")
    try:
        validate_plan(plan)
    except PlanError as exc:
        return GateResult.blocked(f"任务计划校验失败：{exc}")
    return GateResult.ok("任务计划有效，可进入交付验收")


# ---------------------------------------------------------------------------
# delivery 阶段：交付验收（C/D 线）
# ---------------------------------------------------------------------------

def delivery_run(context: dict[str, Any]) -> dict[str, Any]:
    """对交付目录跑清单、冻结矩阵与验收，产出可复验的交付包。

    输入：context 中的 ``target_dir``（交付目录）与可选 ``package_dir``。
    """
    target_dir = context.get("target_dir")
    if not target_dir:
        raise ValueError("缺少交付目录 target_dir")
    target = Path(target_dir).resolve()
    if not target.is_dir():
        raise ValueError(f"交付目录不存在：{target}")

    checks: list[dict[str, Any]] = []

    # 1. 生成并校验交付物清单
    manifest = build_manifest(target, produced_by="pipeline")
    verify_manifest(target)
    checks.append({"name": "manifest", "ok": True,
                   "detail": f"{len(manifest['files'])} 个文件，根哈希 {manifest['root_hash'][:16]}…"})

    # 2. 若提供验收包，跑冻结矩阵与验收
    acceptance: dict[str, Any] | None = None
    package_dir = context.get("package_dir")
    if package_dir:
        from se_agent.delivery.acceptance import run_acceptance

        report = run_acceptance(target, package_dir)
        acceptance = report
        checks.append({"name": "acceptance", "ok": report.get("status") == "passed",
                       "detail": f"{report.get('summary', {}).get('passed')}"
                                 f"/{report.get('summary', {}).get('total')} 通过"})

    summary = {
        "manifest_root": manifest["root_hash"],
        "files": len(manifest["files"]),
        "acceptance": acceptance.get("status") if acceptance else "skipped",
    }
    return {"summary": summary, "manifest": manifest,
            "acceptance": acceptance, "checks": checks}


def delivery_gate(context: dict[str, Any], result: dict[str, Any]) -> GateResult:
    checks = result.get("checks", [])
    failed = [c for c in checks if c.get("ok") is False]
    if failed:
        return GateResult.blocked(
            "交付验收未通过：" + "；".join(c.get("name", "?") for c in failed),
            checks,
        )
    return GateResult.ok("交付验收通过", checks)


# ---------------------------------------------------------------------------
# 默认阶段装配
# ---------------------------------------------------------------------------

def default_stages() -> list[Stage]:
    """返回默认的三阶段端到端流水线。"""
    return [
        Stage(
            name="requirements",
            run=requirements_run,
            gate=requirements_gate,
            description="需求生成：载入/校验设计规格，产出 A→B 交接物",
        ),
        Stage(
            name="orchestration",
            run=orchestration_run,
            gate=orchestration_gate,
            deps=["requirements"],
            description="任务编排：分解任务并校验计划依赖与覆盖",
        ),
        Stage(
            name="delivery",
            run=delivery_run,
            gate=delivery_gate,
            deps=["orchestration"],
            description="交付验收：清单、冻结矩阵、验收与可复验打包",
        ),
    ]
