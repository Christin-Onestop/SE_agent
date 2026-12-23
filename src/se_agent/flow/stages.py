"""三线桥接：每条主线的执行逻辑与产物契约。

把三条主线串成一条线性流程，每条线产出可交给人工检查的「产物」（artifact）：

- ``requirements``：``idea`` → 多角色论证 → ``DesignSpecification``（契约 JSON）。
- ``orchestration``：``spec`` → 任务分解 → ``task plan``（校验通过的计划 JSON）。
- ``delivery``：``spec + plan`` → 交付闭环（测试矩阵、冻结变更包、验收、RTM）。

每个 ``run_<stage>`` 返回 ``{"artifact": {...}, "summary": {...}}``；``artifact``
会被写进流程存储，供人工检查（批准 / 编辑 / 驳回）。编辑后产物会被重新校验，
校验通过才允许进入下一阶段。

模型调用：
- 默认 ``mode="deepseek"`` 调用真实模型（需求论证与任务分解）；``mode="mock"``
  仅用于离线演示，产出固定场景的规格与示例计划骨架。
- 任务编排：真实分解需 LLM；mock 下若未提供现成计划，则给出可编辑的
  最小示例计划骨架（仍须通过 ``validate_plan``）。
- 交付验收：离线闭环不依赖模型，但需要交付目录与用例；缺料时如实停在
  待人工补充，而非伪造通过。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from se_agent.flow.flow_store import FlowError

# 各阶段产物的「类型」，用于前端区分展示方式。
ARTIFACT_SPEC = "spec"
ARTIFACT_PLAN = "plan"
ARTIFACT_DELIVERY = "delivery"


# ---------------------------------------------------------------------------
# 需求论证（线一）
# ---------------------------------------------------------------------------

def run_requirements(idea: str, *, data_dir: str, mode: str = "deepseek") -> dict[str, Any]:
    """idea → DesignSpecification（契约 JSON）。"""
    from se_agent.core.schemas import RunConfig
    from se_agent.orchestration.contracts import parse_design_spec
    from se_agent.pipeline.requirements_engine import RequirementsEngine

    config = RunConfig(mode="mock" if mode == "mock" else "deepseek")
    engine = RequirementsEngine(data_dir, config=config)
    outcome = engine.run(idea)

    if outcome["status"] != "completed":
        raise FlowError(
            f"需求论证未收敛：{outcome.get('reason', '未提供原因')}"
        )

    spec_obj = outcome["spec"]
    # 转成契约格式（parse_design_spec 兼容原生 DesignSpecification）。
    contract = parse_design_spec(
        json.dumps(spec_obj.model_dump(mode="json"), ensure_ascii=False)
    )
    summary = {
        "spec_id": contract["spec"]["spec_id"],
        "title": contract["spec"]["title"],
        "requirements": len(contract["requirements"]),
        "modules": len(contract["modules"]),
    }
    return {"artifact": contract, "summary": summary, "kind": ARTIFACT_SPEC}


def validate_requirements_artifact(artifact: dict[str, Any]) -> None:
    """编辑后的规格必须仍是合法契约，否则拒绝进入下一阶段。"""
    from se_agent.orchestration.contracts import ContractError, validate_design_spec

    try:
        validate_design_spec(artifact)
    except ContractError as exc:
        raise FlowError(f"规格校验失败：{exc}") from exc


# ---------------------------------------------------------------------------
# 任务编排（线二）
# ---------------------------------------------------------------------------

def run_orchestration(
    spec: dict[str, Any],
    *,
    mode: str = "deepseek",
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """spec → task plan。有现成计划则校验，否则用 LLM 分解（mock 下给示例骨架）。"""
    from se_agent.orchestration.contracts import validate_design_spec
    from se_agent.orchestration.plan import validate_plan

    spec = validate_design_spec(spec)

    if plan is not None:
        validate_plan(plan)
        data = plan
        source = "provided"
    elif mode == "mock":
        # 离线：用规格里的需求生成最小示例计划骨架，供人工检查/编辑。
        data = _sample_plan(spec)
        source = "sample"
    else:
        from se_agent.orchestration.quality import quality_decompose

        outcome = quality_decompose(json.dumps(spec, ensure_ascii=False))
        data = outcome["plan"]
        source = "llm"

    summary = {
        "plan_id": data.get("plan_id"),
        "tasks": len(data.get("tasks", [])),
        "requirements": len(data.get("requirement_ids", [])),
        "source": source,
    }
    return {"artifact": data, "summary": summary, "kind": ARTIFACT_PLAN}


def validate_orchestration_artifact(artifact: dict[str, Any]) -> None:
    """编辑后的计划必须仍是合法计划（DAG、覆盖、字段完整）。"""
    from se_agent.orchestration.plan import PlanError, validate_plan

    try:
        validate_plan(artifact)
    except PlanError as exc:
        raise FlowError(f"计划校验失败：{exc}") from exc


def _sample_plan(spec: dict[str, Any]) -> dict[str, Any]:
    """由规格生成最小示例计划骨架（离线占位，供人工检查/编辑）。"""
    from se_agent.orchestration.contracts import content_hash

    req_ids = [r["id"] for r in spec.get("requirements", [])]
    plan_id = f"PLAN-{content_hash(spec).split(':')[1][:12]}"
    spec_id = spec["spec"]["spec_id"]
    tasks: list[dict[str, Any]] = []
    if req_ids:
        tasks.append({
            "id": "T01",
            "name": "实现核心功能",
            "type": "code",
            "owner": "dev",
            "requirements": list(req_ids),
            "depends_on": [],
            "outputs": ["src/main.py"],
            "acceptance": ["核心需求全部可运行"],
        })
        tasks.append({
            "id": "T02",
            "name": "验证与验收",
            "type": "test",
            "owner": "qa",
            "requirements": list(req_ids),
            "depends_on": ["T01"],
            "outputs": ["tests/test_main.py"],
            "acceptance": ["测试全通过"],
        })
    return {
        "plan_id": plan_id,
        "spec_id": spec_id,
        "requirement_ids": req_ids,
        "tasks": tasks,
    }


# ---------------------------------------------------------------------------
# 交付验收（线三）
# ---------------------------------------------------------------------------

def run_delivery(
    spec: dict[str, Any],
    plan: dict[str, Any],
    *,
    target_dir: str | None = None,
    cases: Any = None,
    approved_by: str = "",
) -> dict[str, Any]:
    """spec + plan → 交付闭环（测试矩阵、冻结包、验收、RTM）。

    离线闭环不依赖模型，但需要：
    - ``target_dir``：交付目录（须含 manifest.json，可由编码线产出）。
    - ``cases``：验收用例；未提供时按规格自动生成草稿用例。
    """
    from se_agent.delivery.change_package import create_package
    from se_agent.delivery.rtm import build_rtm
    from se_agent.delivery.test_matrix import build_test_matrix, generate_cases
    from se_agent.orchestration.contracts import validate_design_spec
    from se_agent.orchestration.plan import validate_plan

    spec = validate_design_spec(spec)
    validate_plan(plan)

    approver = approved_by or "flow"
    if cases is None:
        cases = generate_cases(spec)

    matrix = build_test_matrix(spec, cases, approved_by=approver)

    # 冻结变更包（不需要交付目录，只冻结规格+矩阵+用例）。
    pkg_dir = Path(tempfile.mkdtemp(prefix="se-agent-pkg-")) / "package"
    manifest = create_package(pkg_dir, spec=spec, matrix=matrix, approved_by=approver)

    # 若有交付目录，跑独立验收并生成 RTM；否则如实标注未验收。
    acceptance = None
    if target_dir:
        from se_agent.delivery.acceptance import run_acceptance

        target = Path(target_dir).resolve()
        if not (target / "manifest.json").exists():
            raise FlowError(f"交付目录缺少 manifest.json：{target}")
        report = run_acceptance(target, pkg_dir)
        acceptance = report

    rtm = build_rtm(spec, plan, matrix, acceptance)

    summary = {
        "matrix_hash": matrix["matrix_hash"][:16],
        "cases": len(matrix["cases"]),
        "package_hash": manifest["package_hash"][:16],
        "acceptance": acceptance.get("status") if acceptance else "skipped",
        "rtm_p0_complete": rtm.get("summary", {}).get("p0_complete", False),
        "rtm_complete": rtm.get("complete", False),
    }
    artifact = {
        "spec_id": spec["spec"]["spec_id"],
        "plan_id": plan.get("plan_id"),
        "matrix": matrix,
        "package": manifest,
        "acceptance": acceptance,
        "rtm": rtm,
    }
    return {"artifact": artifact, "summary": summary, "kind": ARTIFACT_DELIVERY}


def validate_delivery_artifact(artifact: dict[str, Any]) -> None:
    """编辑后的交付产物结构校验（轻量：保证关键字段在）。"""
    if not isinstance(artifact, dict) or "matrix" not in artifact:
        raise FlowError("交付产物缺少测试矩阵")
