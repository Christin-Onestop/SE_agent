from __future__ import annotations

import json

from delivery_helpers import (
    SPEC,
    default_cases,
    rewrite_zip,
    write_json_file,
    write_package_tests,
    write_target,
)

from se_agent.delivery.change_package import load_package
from se_agent.delivery.cli import main
from se_agent.delivery.test_matrix import build_test_matrix


def _plan_file(tmp_path):
    plan = {
        "plan_id": "PLAN-CLI",
        "requirement_ids": ["R-001", "R-002", "R-003"],
        "tasks": [
            {"id": "T-001", "name": "待办接口", "type": "code", "requirements": ["R-001"]},
            {"id": "T-002", "name": "关键词筛选", "type": "code", "requirements": ["R-002"]},
            {"id": "T-003", "name": "错误提示", "type": "code", "requirements": ["R-003"]},
        ],
    }
    return write_json_file(tmp_path / "plan.json", plan)


def test_cli_matrix_freeze_accept_rtm_export_verify_happy_path(tmp_path, capsys):
    target = write_target(tmp_path / "target")
    spec_path = write_json_file(tmp_path / "spec.json", SPEC)
    cases_path = write_json_file(tmp_path / "cases.json", default_cases())
    tests_root = write_package_tests(tmp_path / "d-tests")
    matrix_path = tmp_path / "matrix.json"
    package = tmp_path / "pkg"
    report_dir = tmp_path / "report"
    rtm_dir = tmp_path / "rtm"
    zip_path = tmp_path / "delivery.zip"
    verify_dir = tmp_path / "verify"
    plan_path = _plan_file(tmp_path)

    assert main([
        "build-matrix", "--spec", str(spec_path), "--cases", str(cases_path),
        "--approved-by", "D", "--output", str(matrix_path),
        "--freeze-file", "tests/test_builder.py", "--target", str(target),
    ]) == 0
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    assert matrix["frozen_files"].keys() == {"tests/test_builder.py"}
    assert "测试矩阵已生成" in capsys.readouterr().out

    assert main([
        "freeze", "--spec", str(spec_path), "--matrix", str(matrix_path),
        "--tests-dir", str(tests_root), "--approved-by", "D", "--out", str(package),
    ]) == 0
    assert "变更包已冻结" in capsys.readouterr().out

    assert main([
        "accept", "--target", str(target), "--package", str(package),
        "--out", str(report_dir),
    ]) == 0
    assert (report_dir / "acceptance.json").is_file()
    assert "验收结论：passed" in capsys.readouterr().out

    assert main([
        "rtm", "--package", str(package), "--plan", str(plan_path),
        "--acceptance", str(report_dir / "acceptance.json"), "--out-dir", str(rtm_dir),
    ]) == 0
    assert "RTM：完整" in capsys.readouterr().out
    assert (rtm_dir / "rtm.json").is_file()
    assert "已验收" in (rtm_dir / "rtm.md").read_text(encoding="utf-8")

    assert main([
        "export", "--target", str(target), "--output", str(zip_path),
    ]) == 0
    assert "交付包已导出" in capsys.readouterr().out
    assert zip_path.is_file()

    assert main([
        "verify", "--zip", str(zip_path), "--package", str(package),
        "--acceptance", str(report_dir / "acceptance.json"), "--out", str(verify_dir),
    ]) == 0
    assert "复验结论：通过" in capsys.readouterr().out
    stored = json.loads((verify_dir / "verification.json").read_text(encoding="utf-8"))
    assert stored["ok"] is True

    html_path = tmp_path / "evidence" / "report.html"
    json_path = tmp_path / "evidence" / "report.json"
    assert main([
        "report", "--package", str(package),
        "--acceptance", str(report_dir / "acceptance.json"),
        "--rtm", str(rtm_dir / "rtm.json"),
        "--verification", str(verify_dir / "verification.json"),
        "--out", str(html_path), "--json", str(json_path),
    ]) == 0
    assert "证据链完整" in capsys.readouterr().out
    assert "独立验收用例" in html_path.read_text(encoding="utf-8")
    assert json.loads(json_path.read_text(encoding="utf-8"))["overall_ok"] is True


def test_cli_verify_returns_nonzero_on_tamper_and_accept_on_failed_target(tmp_path, capsys):
    target = write_target(tmp_path / "target")
    spec_path = write_json_file(tmp_path / "spec.json", SPEC)
    cases_path = write_json_file(tmp_path / "cases.json", default_cases())
    tests_root = write_package_tests(tmp_path / "d-tests")
    matrix_path = tmp_path / "matrix.json"
    package = tmp_path / "pkg"
    assert main([
        "build-matrix", "--spec", str(spec_path), "--cases", str(cases_path),
        "--approved-by", "D", "--output", str(matrix_path),
    ]) == 0
    capsys.readouterr()
    assert main([
        "freeze", "--spec", str(spec_path), "--matrix", str(matrix_path),
        "--tests-dir", str(tests_root), "--approved-by", "D", "--out", str(package),
    ]) == 0
    capsys.readouterr()
    zip_path = tmp_path / "delivery.zip"
    assert main(["export", "--target", str(target), "--output", str(zip_path)]) == 0
    capsys.readouterr()

    tampered = rewrite_zip(
        zip_path, tmp_path / "tampered.zip", replace={"app.py": b"print('tampered')\n"},
    )
    verify_dir = tmp_path / "verify"
    assert main([
        "verify", "--zip", str(tampered), "--package", str(package), "--out", str(verify_dir),
    ]) == 1
    output = capsys.readouterr().out
    assert "复验结论：失败" in output
    assert "修改 app.py" in output
    stored = json.loads((verify_dir / "verification.json").read_text(encoding="utf-8"))
    assert stored["ok"] is False

    broken_target = write_target(tmp_path / "broken-target", broken=True)
    assert main([
        "accept", "--target", str(broken_target), "--package", str(package),
        "--out", str(tmp_path / "broken-report"),
    ]) == 1
    output = capsys.readouterr().out
    assert "验收结论：failed" in output
    assert "TC-002" in output


def test_cli_reapprove_records_revision_and_reports_errors(tmp_path, capsys):
    target = write_target(tmp_path / "target")
    spec_path = write_json_file(tmp_path / "spec.json", SPEC)
    cases = default_cases()
    matrix_path = write_json_file(
        tmp_path / "matrix.json", build_test_matrix(SPEC, cases, approved_by="D")
    )
    package = tmp_path / "pkg"
    assert main([
        "freeze", "--spec", str(spec_path), "--matrix", str(matrix_path),
        "--approved-by", "D", "--out", str(package),
    ]) == 0
    capsys.readouterr()

    changed_cases = default_cases()
    changed_cases[2]["title"] = "错误提示（修订）"
    changed_path = write_json_file(tmp_path / "cases-v2.json", changed_cases)
    matrix_v2 = tmp_path / "matrix-v2.json"
    assert main([
        "build-matrix", "--spec", str(spec_path), "--cases", str(changed_path),
        "--approved-by", "A", "--output", str(matrix_v2),
    ]) == 0
    capsys.readouterr()
    package_v2 = tmp_path / "pkg-v2"
    assert main([
        "reapprove", "--package", str(package), "--matrix", str(matrix_v2),
        "--approved-by", "A", "--reason", "补充边界说明", "--out", str(package_v2),
    ]) == 0
    assert "已重新审批" in capsys.readouterr().out
    loaded = load_package(package_v2)
    assert loaded["manifest"]["revisions"][0]["approver"] == "A"
    assert loaded["manifest"]["revisions"][0]["reason"] == "补充边界说明"
    assert target.is_dir()

    assert main(["build-matrix", "--spec", str(tmp_path / "missing.json"),
                 "--approved-by", "D", "--output", str(tmp_path / "x.json")]) == 2
    assert "交付验收错误" in capsys.readouterr().err
