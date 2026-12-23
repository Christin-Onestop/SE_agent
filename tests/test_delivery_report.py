"""交付证据报告：证据链汇总、诚实状态、哈希一致性与 HTML 转义。"""

from __future__ import annotations

import json

import pytest
from delivery_helpers import SPEC, default_cases, make_package, write_json_file, write_target

from se_agent.delivery.acceptance import run_acceptance
from se_agent.delivery.report import (
    ReportError,
    collect_report,
    render_evidence_html,
    write_report_html,
)
from se_agent.delivery.rtm import build_rtm
from se_agent.delivery.verify import export_package, verify_package

PLAN = {
    "tasks": [
        {"id": "T-001", "requirements": ["R-001"]},
        {"id": "T-002", "requirements": ["R-002"]},
        {"id": "T-003", "requirements": ["R-003"]},
    ]
}


def _evidence(tmp_path):
    target = write_target(tmp_path / "target")
    matrix, package = make_package(tmp_path)
    acceptance = run_acceptance(target, package, output_dir=tmp_path / "acceptance")
    rtm = build_rtm(SPEC, PLAN, matrix, acceptance)
    export_package(target, tmp_path / "delivery.zip")
    verify_package(
        tmp_path / "delivery.zip", package,
        recorded_acceptance=tmp_path / "acceptance" / "acceptance.json",
        output_dir=tmp_path / "verify",
    )
    return {
        "acceptance": tmp_path / "acceptance" / "acceptance.json",
        "rtm": write_json_file(tmp_path / "rtm.json", rtm),
        "verification": tmp_path / "verify" / "verification.json",
        "package": package,
    }


def test_report_collects_full_evidence_chain(tmp_path):
    paths = _evidence(tmp_path)
    report = collect_report(
        paths["package"], acceptance=paths["acceptance"],
        rtm=paths["rtm"], verification=paths["verification"],
    )
    assert report["overall_ok"] is True
    assert report["artifact_type"] == "delivery_evidence_report"
    assert report["case_count"] == 3
    assert report["approved_by"] == "D"
    assert [check["status"] for check in report["checks"]] == ["ok"] * 4
    assert report["matrix_hash"].startswith("sha256:")
    text = render_evidence_html(report)
    assert "独立验收用例" in text and "需求追踪矩阵（RTM）" in text
    assert "TC-001" in text and report["matrix_hash"] in text
    assert "证据链完整" in text
    assert "<script" not in text
    written = write_report_html(report, tmp_path / "out" / "report.html")
    assert written.read_text(encoding="utf-8") == text


def test_report_marks_missing_evidence_as_not_provided(tmp_path):
    _, package = make_package(tmp_path)
    report = collect_report(package)
    assert report["overall_ok"] is False
    assert [check["status"] for check in report["checks"]] == [
        "ok", "not_provided", "not_provided", "not_provided",
    ]
    text = render_evidence_html(report)
    assert "未提供" in text
    assert "不计为通过" in text
    assert "证据链不完整" in text


def test_report_rejects_evidence_from_another_matrix(tmp_path):
    paths = _evidence(tmp_path)
    with pytest.raises(ReportError, match="哈希不一致"):
        collect_report(paths["package"], acceptance={"matrix_hash": "sha256:" + "0" * 64})
    assert paths["acceptance"].is_file()
    with pytest.raises(ReportError, match="找不到验收记录"):
        collect_report(paths["package"], acceptance=tmp_path / "missing.json")


def test_report_escapes_dynamic_text(tmp_path):
    cases = default_cases()
    cases[0]["title"] = '<script>alert("x")</script>'
    _, package = make_package(tmp_path, cases=cases)
    report = collect_report(package)
    text = render_evidence_html(report)
    assert "<script>" not in text
    assert "&lt;script&gt;" in text
    assert "alert(&quot;x&quot;)" in text


def test_report_shows_failed_verification_details(tmp_path):
    paths = _evidence(tmp_path)
    data = json.loads(paths["verification"].read_text(encoding="utf-8"))
    data["ok"] = False
    data["errors"] = ["复验未通过：改了一个交付文件"]
    data["manifest"]["differences"] = [{"kind": "modified", "path": "app.py"}]
    report = collect_report(
        paths["package"], acceptance=paths["acceptance"], rtm=paths["rtm"], verification=data,
    )
    assert report["overall_ok"] is False
    text = render_evidence_html(report)
    assert "复验未通过：改了一个交付文件" in text
    assert "modified app.py" in text
    assert "证据链不完整" in text


def test_report_rejects_evidence_bound_to_another_package(tmp_path):
    """重新审批后包哈希变化，旧验收/复验记录不得混入证据链。"""
    paths = _evidence(tmp_path)
    stale_acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))
    stale_acceptance["package_hash"] = "sha256:" + "0" * 64
    with pytest.raises(ReportError, match="冻结变更包与当前不一致"):
        collect_report(paths["package"], acceptance=stale_acceptance)

    stale_verification = json.loads(paths["verification"].read_text(encoding="utf-8"))
    stale_verification["change_package_hash"] = "sha256:" + "0" * 64
    with pytest.raises(ReportError, match="冻结变更包与当前不一致"):
        collect_report(paths["package"], verification=stale_verification)


def test_report_rejects_wrong_artifact_type(tmp_path):
    paths = _evidence(tmp_path)
    data = json.loads(paths["verification"].read_text(encoding="utf-8"))
    data["artifact_type"] = "delivery_acceptance"
    with pytest.raises(ReportError, match="artifact_type 不正确"):
        collect_report(paths["package"], verification=data)
