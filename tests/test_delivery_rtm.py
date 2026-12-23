from __future__ import annotations

import copy

import pytest
from delivery_helpers import SPEC, default_cases

from se_agent.delivery.rtm import RTMError, build_rtm, render_rtm_markdown
from se_agent.delivery.test_matrix import build_test_matrix


def _matrix(cases=None):
    return build_test_matrix(SPEC, cases or default_cases(), approved_by="D")


def _plan_raw():
    return {
        "plan_id": "PLAN-DEMO",
        "requirement_ids": ["R-001", "R-002", "R-003"],
        "tasks": [
            {"id": "T-001", "name": "待办接口", "type": "code", "requirements": ["R-001"]},
            {"id": "T-002", "name": "关键词筛选", "type": "code", "requirements": ["R-002"]},
            {"id": "T-003", "name": "错误提示", "type": "code", "requirements": ["R-003"]},
        ],
    }


def _acceptance(matrix, statuses):
    cases = [{"id": case_id, "status": status} for case_id, status in statuses.items()]
    complete = all(status == "passed" for _, status in statuses.items()) and len(statuses) == len(
        matrix["cases"]
    )
    if complete:
        status = "passed"
    elif any(item == "failed" for _, item in statuses.items()):
        status = "failed"
    else:
        status = "unverified"
    return {
        "matrix_hash": matrix["matrix_hash"],
        "complete": complete,
        "status": status,
        "cases": cases,
    }


def test_rtm_maps_requirements_tasks_tests_and_evidence():
    matrix = _matrix()
    acceptance = _acceptance(matrix, {"TC-001": "passed", "TC-002": "passed", "TC-003": "passed"})
    report = build_rtm(SPEC, _plan_raw(), matrix, acceptance)
    assert report["complete"] is True
    assert report["summary"]["verified"] == 3
    assert report["summary"]["p0_total"] == 2
    assert report["summary"]["p0_complete"] is True
    assert report["summary"]["p0_verified"] == 2
    assert report["gaps"] == []
    rows = {row["requirement_id"]: row for row in report["rows"]}
    assert rows["R-001"]["modules"] == ["MOD-01"]
    assert rows["R-001"]["tasks"] == ["T-001"]
    assert rows["R-001"]["tests"] == ["TC-001"]
    assert rows["R-001"]["evidence"] == [{"case": "TC-001", "status": "passed"}]
    assert rows["R-001"]["status"] == "verified"
    assert rows["R-001"]["p0"] is True
    assert rows["R-003"]["p0"] is False
    markdown = render_rtm_markdown(report)
    assert "# 需求追踪矩阵（RTM）" in markdown
    assert "| R-001 | Must | MOD-01 | T-001 | TC-001 | 已验收 | TC-001 通过 |" in markdown
    assert "无。所有需求均已映射任务、测试并通过验收。" in markdown


def test_rtm_without_acceptance_marks_not_run_and_complete_false():
    matrix = _matrix()
    report = build_rtm(SPEC, _plan_raw(), matrix, None)
    assert report["complete"] is False
    assert report["summary"]["not_run"] == 3
    assert all(row["status"] == "not_run" for row in report["rows"])
    assert any("R-001（Must）尚无验收证据" in gap for gap in report["gaps"])
    assert "待验收" in render_rtm_markdown(report)


def test_rtm_reports_missing_task_and_missing_test():
    plan_only_one = {"tasks": [
        {"id": "T-001", "requirements": ["R-001"]},
    ]}
    partial_matrix = _matrix([default_cases()[0]])
    acceptance = _acceptance(partial_matrix, {"TC-001": "passed"})
    missing_task = build_rtm(SPEC, plan_only_one, partial_matrix, acceptance)
    rows = {row["requirement_id"]: row for row in missing_task["rows"]}
    assert rows["R-001"]["status"] == "verified"
    assert rows["R-002"]["status"] == "missing_task"
    assert "缺少承接任务" in rows["R-002"]["gaps"]
    assert "缺少独立验收测试" in rows["R-002"]["gaps"]
    assert missing_task["summary"]["missing_task"] == 2
    assert missing_task["complete"] is False

    missing_test = build_rtm(SPEC, _plan_raw(), partial_matrix, acceptance)
    rows = {row["requirement_id"]: row for row in missing_test["rows"]}
    assert rows["R-001"]["status"] == "verified"
    assert rows["R-002"]["status"] == "missing_test"
    assert rows["R-003"]["status"] == "missing_test"
    assert missing_test["summary"]["missing_test"] == 2
    assert "R-002（Must）缺少独立验收测试。" in missing_test["gaps"]


def test_rtm_reports_failed_and_pending_evidence():
    matrix = _matrix()
    acceptance = _acceptance(matrix, {"TC-001": "passed", "TC-002": "failed"})
    report = build_rtm(SPEC, _plan_raw(), matrix, acceptance)
    rows = {row["requirement_id"]: row for row in report["rows"]}
    assert rows["R-001"]["status"] == "verified"
    assert rows["R-002"]["status"] == "failed"
    assert rows["R-003"]["status"] == "not_run"
    assert report["summary"]["failed"] == 1
    assert report["summary"]["not_run"] == 1
    assert report["summary"]["p0_verified"] == 1
    assert report["summary"]["p0_complete"] is False
    assert report["complete"] is False
    assert "R-002（Must）验收用例未通过：TC-002。" in report["gaps"]
    assert "R-003（Should）验收尚未完成：TC-003。" in report["gaps"]
    assert report["acceptance_status"] == "failed"


def test_rtm_rejects_acceptance_from_other_matrix():
    matrix = _matrix()
    acceptance = _acceptance(matrix, {"TC-001": "passed", "TC-002": "passed", "TC-003": "passed"})
    acceptance["matrix_hash"] = "sha256:" + "0" * 64
    with pytest.raises(RTMError, match="哈希不一致"):
        build_rtm(SPEC, _plan_raw(), matrix, acceptance)


def test_rtm_rejects_unknown_requirements_and_invalid_plans():
    matrix = _matrix()
    bad_ref = {"tasks": [{"id": "T-001", "requirements": ["R-404"]}]}
    with pytest.raises(RTMError, match="不存在的需求"):
        build_rtm(SPEC, bad_ref, matrix)
    with pytest.raises(RTMError, match="非空 tasks"):
        build_rtm(SPEC, {"tasks": []}, matrix)
    duplicate = {"tasks": [
        {"id": "T-001", "requirements": ["R-001"]},
        {"id": "T-001", "requirements": ["R-002"]},
    ]}
    with pytest.raises(RTMError, match="任务编号重复"):
        build_rtm(SPEC, duplicate, matrix)
    with pytest.raises(RTMError, match="缺少 requirements/requirement_ids"):
        build_rtm(SPEC, {"tasks": [{"id": "T-001"}]}, matrix)

    tampered = copy.deepcopy(matrix)
    tampered["cases"][0]["title"] = "篡改"
    with pytest.raises(RTMError, match="测试矩阵无效"):
        build_rtm(SPEC, _plan_raw(), tampered)


def test_rtm_accepts_plan_contract_task_shape():
    matrix = _matrix()
    contract_plan = {"tasks": [
        {"id": "T-001", "requirement_ids": ["R-001", "R-002"]},
        {"id": "T-002", "requirement_ids": ["R-003"]},
    ]}
    acceptance = _acceptance(matrix, {"TC-001": "passed", "TC-002": "passed", "TC-003": "passed"})
    report = build_rtm(SPEC, contract_plan, matrix, acceptance)
    rows = {row["requirement_id"]: row for row in report["rows"]}
    assert rows["R-001"]["tasks"] == ["T-001"]
    assert rows["R-002"]["tasks"] == ["T-001"]
    assert rows["R-003"]["tasks"] == ["T-002"]
    assert report["complete"] is True
