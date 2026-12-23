"""需求追踪矩阵（RTM）：需求 → 模块 → 任务 → 验收用例 → 验收证据。

由程序校验覆盖：每条 P0（Must）需求必须有承接任务、独立测试与通过证据；
缺口单列，不用默认值伪装通过（FR-26、AC-08）。只读规格/计划/矩阵/验收记录。
"""

from __future__ import annotations

from typing import Any

from .spec import normalize_spec
from .test_matrix import TestMatrixError, validate_test_matrix

RTM_VERSION = "0.1"
ARTIFACT_TYPE = "delivery_rtm"
STATUS_LABELS = {
    "verified": "已验收",
    "failed": "未通过",
    "not_run": "待验收",
    "missing_task": "缺任务",
    "missing_test": "缺测试",
}
CASE_LABELS = {"passed": "通过", "failed": "未通过", "not_run": "未执行"}


class RTMError(ValueError):
    """RTM 输入不一致或引用了不存在的对象。"""


def _task_requirements(task: dict[str, Any]) -> list[str]:
    for key in ("requirements", "requirement_ids"):
        if key in task:
            value = task[key]
            if not isinstance(value, list) or any(not isinstance(ref, str) for ref in value):
                raise RTMError(f"{task.get('id')} 的 {key} 必须是字符串数组")
            return list(value)
    raise RTMError(f"任务 {task.get('id')} 缺少 requirements/requirement_ids")


def _plan_tasks(plan: Any, requirement_ids: set[str]) -> list[tuple[str, list[str]]]:
    if not isinstance(plan, dict):
        raise RTMError("任务计划根节点必须是对象")
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise RTMError("任务计划缺少非空 tasks")
    result: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for task in tasks:
        if not isinstance(task, dict):
            raise RTMError("任务计划中的任务必须是对象")
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise RTMError("任务计划中的任务缺少有效 id")
        if task_id in seen:
            raise RTMError(f"任务编号重复：{task_id}")
        seen.add(task_id)
        refs = _task_requirements(task)
        unknown = sorted(set(refs) - requirement_ids)
        if unknown:
            raise RTMError(f"{task_id} 引用了规格中不存在的需求：{', '.join(unknown)}")
        result.append((task_id, refs))
    return result


def build_rtm(
    spec: dict[str, Any],
    plan: dict[str, Any],
    matrix: dict[str, Any],
    acceptance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建 RTM 报告并校验覆盖缺口。"""
    normalized = normalize_spec(spec)
    try:
        validate_test_matrix(matrix, spec)
    except TestMatrixError as exc:
        raise RTMError(f"测试矩阵无效：{exc}") from exc
    requirement_ids = {row["id"] for row in normalized["requirements"]}
    plan_tasks = _plan_tasks(plan, requirement_ids)
    tasks_by_requirement: dict[str, list[str]] = {req_id: [] for req_id in requirement_ids}
    for task_id, refs in plan_tasks:
        for ref in refs:
            tasks_by_requirement[ref].append(task_id)

    cases_by_requirement: dict[str, list[str]] = {req_id: [] for req_id in requirement_ids}
    for case in matrix["cases"]:
        for ref in case["requirement_ids"]:
            cases_by_requirement[ref].append(case["id"])

    results: dict[str, str] = {}
    if acceptance is not None:
        if not isinstance(acceptance, dict):
            raise RTMError("验收记录必须是对象")
        if acceptance.get("matrix_hash") != matrix["matrix_hash"]:
            raise RTMError("验收记录与测试矩阵哈希不一致：须重新执行独立验收")
        for case in acceptance.get("cases", []):
            if isinstance(case, dict) and isinstance(case.get("id"), str):
                status = case.get("status")
                results[case["id"]] = status if isinstance(status, str) else "not_run"

    rows: list[dict[str, Any]] = []
    all_gaps: list[str] = []
    for requirement in normalized["requirements"]:
        req_id = requirement["id"]
        tasks = tasks_by_requirement[req_id]
        cases = cases_by_requirement[req_id]
        modules = [
            module["id"] for module in normalized["modules"]
            if req_id in module["requirement_ids"]
        ]
        evidence = [{"case": case_id, "status": results.get(case_id, "not_run")} for case_id in cases]
        statuses = [item["status"] for item in evidence]
        gaps: list[str] = []
        if not tasks:
            gaps.append("缺少承接任务")
        if not cases:
            gaps.append("缺少独立验收测试")
        if not tasks:
            status = "missing_task"
        elif not cases:
            status = "missing_test"
        elif any(item == "failed" for item in statuses):
            status = "failed"
        elif statuses and all(item == "passed" for item in statuses):
            status = "verified"
        else:
            status = "not_run"
        failed_cases = [item["case"] for item in evidence if item["status"] == "failed"]
        pending_cases = [item["case"] for item in evidence if item["status"] != "passed"]
        if failed_cases:
            gaps.append(f"验收用例未通过：{('、'.join(failed_cases))}")
        elif pending_cases and acceptance is None:
            gaps.append("尚无验收证据")
        elif pending_cases:
            gaps.append(f"验收尚未完成：{('、'.join(pending_cases))}")
        label = f"{req_id}（{requirement['priority']}）"
        all_gaps += [f"{label}{gap}。" for gap in gaps]
        rows.append({
            "requirement_id": req_id,
            "priority": requirement["priority"],
            "p0": requirement["priority"] == "Must",
            "description": requirement["description"],
            "acceptance": requirement["acceptance"],
            "modules": modules,
            "tasks": tasks,
            "tests": cases,
            "evidence": evidence,
            "status": status,
            "gaps": gaps,
        })

    summary = {
        "total": len(rows),
        "p0_total": sum(1 for row in rows if row["p0"]),
        "verified": sum(1 for row in rows if row["status"] == "verified"),
        "failed": sum(1 for row in rows if row["status"] == "failed"),
        "not_run": sum(1 for row in rows if row["status"] == "not_run"),
        "missing_task": sum(1 for row in rows if row["status"] == "missing_task"),
        "missing_test": sum(1 for row in rows if row["status"] == "missing_test"),
        "p0_verified": sum(1 for row in rows if row["p0"] and row["status"] == "verified"),
    }
    summary["p0_complete"] = summary["p0_verified"] == summary["p0_total"]
    summary["complete"] = summary["verified"] == summary["total"] and summary["total"] > 0
    return {
        "rtm_version": RTM_VERSION,
        "artifact_type": ARTIFACT_TYPE,
        "spec_ref": dict(matrix["spec_ref"]),
        "matrix_hash": matrix["matrix_hash"],
        "acceptance_status": acceptance.get("status") if acceptance is not None else None,
        "summary": summary,
        "complete": summary["complete"],
        "gaps": all_gaps,
        "rows": rows,
    }


def render_rtm_markdown(report: dict[str, Any]) -> str:
    """把 RTM 报告渲染为 Markdown 表格。"""
    summary = report["summary"]
    overall = "已验收" if report["complete"] else "未完成"
    lines = [
        "# 需求追踪矩阵（RTM）",
        "",
        f"- 规格：`{report['spec_ref']['spec_id']}`（`{report['spec_ref']['spec_hash']}`）",
        f"- 测试矩阵哈希：`{report['matrix_hash']}`",
        f"- 验收结论：{overall}（已验收 {summary['verified']}/{summary['total']}；"
        f"P0 已验收 {summary['p0_verified']}/{summary['p0_total']}）",
        "",
        "| 需求 | 优先级 | 模块 | 任务 | 验收用例 | 状态 | 证据 |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        modules = "、".join(row["modules"]) or "—"
        tasks = "、".join(row["tasks"]) or "—"
        tests = "、".join(row["tests"]) or "—"
        evidence = "；".join(
            f"{item['case']} {CASE_LABELS.get(item['status'], item['status'])}"
            for item in row["evidence"]
        ) or "—"
        status = STATUS_LABELS.get(row["status"], row["status"])
        lines.append(
            f"| {row['requirement_id']} | {row['priority']} | {modules} | {tasks} | "
            f"{tests} | {status} | {evidence} |"
        )
    lines += ["", "## 覆盖缺口", ""]
    if report["gaps"]:
        lines += [f"- {gap}" for gap in report["gaps"]]
    else:
        lines.append("无。所有需求均已映射任务、测试并通过验收。")
    return "\n".join(lines) + "\n"
