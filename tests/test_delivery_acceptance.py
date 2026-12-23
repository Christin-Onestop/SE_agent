from __future__ import annotations

import sys

import pytest
from delivery_helpers import (
    APP_SOURCE,
    SPEC,
    make_package,
    write_target,
)

from se_agent.delivery.acceptance import (
    AcceptanceError,
    judge_command_output,
    run_acceptance,
)
from se_agent.delivery.common import sha256_file
from se_agent.delivery.manifest import build_manifest, verify_manifest


def _single_command_cases(command: list[str], **extra):
    case = {
        "id": "TC-001",
        "requirement_ids": ["R-001"],
        "title": "单用例",
        "kind": "command",
        "command": command,
    }
    case.update(extra)
    return [case]


def test_acceptance_passes_command_and_http_cases_in_isolated_copy(tmp_path):
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    out = tmp_path / "report"
    report = run_acceptance(target, package, output_dir=out)
    assert report["status"] == "passed"
    assert report["complete"] is True
    assert report["summary"] == {"total": 3, "passed": 3, "failed": 0, "not_run": 0}
    assert all(case["status"] == "passed" for case in report["cases"])
    assert report["target_manifest_root_hash"] == verify_manifest(target)["root_hash"]
    assert (out / "acceptance.json").is_file()
    assert (out / "logs" / "TC-001.log").is_file()
    assert (out / "logs" / "TC-002.log").is_file()
    # 验收在临时副本中运行，不改动交付目录。
    assert not (target / "tests" / "acceptance").exists()
    assert verify_manifest(target)["root_hash"] == report["target_manifest_root_hash"]


def test_acceptance_records_failed_case_and_is_not_complete(tmp_path):
    target = write_target(tmp_path / "target", broken=True)
    _, package = make_package(tmp_path)
    report = run_acceptance(target, package)
    cases = {case["id"]: case for case in report["cases"]}
    assert cases["TC-001"]["status"] == "passed"
    assert cases["TC-002"]["status"] == "failed"
    assert cases["TC-002"]["reason"].startswith("退出码")
    assert cases["TC-002"]["exit_code"] not in (0, None)
    assert cases["TC-003"]["status"] == "passed"
    assert report["complete"] is False
    assert report["status"] == "failed"
    assert report["summary"] == {"total": 3, "passed": 2, "failed": 1, "not_run": 0}


def test_acceptance_rejects_target_modified_after_manifest(tmp_path):
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    (target / "app.py").write_text(APP_SOURCE + "\n# tampered", encoding="utf-8")
    with pytest.raises(AcceptanceError, match="清单校验失败"):
        run_acceptance(target, package)


def test_acceptance_rejects_modified_frozen_file_even_with_rebuilt_manifest(tmp_path):
    target = write_target(tmp_path / "target")
    frozen = {"tests/test_builder.py": sha256_file(target / "tests" / "test_builder.py")}
    _, package = make_package(tmp_path, frozen_files=frozen)
    (target / "tests" / "test_builder.py").write_text(
        "def test_builder_own_filter():\n    assert True\n", encoding="utf-8"
    )
    build_manifest(target)
    with pytest.raises(AcceptanceError, match="冻结文件被修改或缺失"):
        run_acceptance(target, package)


def test_acceptance_rejects_conflicting_frozen_acceptance_test_in_target(tmp_path):
    target = write_target(tmp_path / "target")
    conflict = target / "tests" / "acceptance"
    conflict.mkdir(parents=True)
    (conflict / "test_todos.py").write_text(
        "def test_r002_keyword_filter():\n    assert True\n", encoding="utf-8"
    )
    build_manifest(target)
    _, package = make_package(tmp_path)
    with pytest.raises(AcceptanceError, match="同名文件不一致"):
        run_acceptance(target, package)


def test_manual_cases_remain_not_run_and_unverified(tmp_path):
    target = write_target(tmp_path / "target")
    cases = [{
        "id": "TC-001", "requirement_ids": ["R-001"], "title": "人工检查页面",
        "kind": "manual", "instructions": "打开页面确认列表非空。",
    }]
    _, package = make_package(tmp_path, cases=cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["status"] == "unverified"
    assert report["complete"] is False
    assert report["summary"] == {"total": 1, "passed": 0, "failed": 0, "not_run": 1}
    assert report["cases"][0]["status"] == "not_run"
    assert "不判定通过" in report["cases"][0]["reason"]


@pytest.mark.parametrize(
    ("command", "returncode", "output", "expected"),
    [
        (["python", "-m", "pytest", "-q"], 0, "2 passed in 0.12s", True),
        (["python", "-m", "pytest", "-q"], 0, "3 skipped in 0.05s", False),
        (["python", "-m", "pytest", "-q"], 0, "no tests ran in 0.01s", False),
        (["python", "-m", "pytest", "-q"], 0, "collected 0 items\n", False),
        (["python", "-m", "pytest", "-q"], 0, "1 passed, 2 skipped in 0.1s", True),
        (["python", "-m", "pytest", "-q"], 1, "1 failed in 0.1s", False),
        (["python", "-m", "unittest"], 0, "Ran 0 tests in 0.000s\n\nOK", False),
        (
            ["python", "-m", "unittest"],
            0,
            "Ran 3 tests in 0.000s\n\nOK (skipped=3)",
            False,
        ),
        (["python", "-c", "print('ok')"], 0, "ok\n", True),
        (["python", "-c", "raise SystemExit(2)"], 2, "", False),
    ],
)
def test_command_output_judgement_rejects_zero_or_skipped_tests(
    command, returncode, output, expected
):
    ok, reason = judge_command_output(command, returncode, output)
    assert ok is expected
    if not expected:
        assert reason


def test_http_case_failures_report_status_and_missing_fields(tmp_path):
    target = write_target(tmp_path / "target")
    status_cases = [{
        "id": "TC-001", "requirement_ids": ["R-001"], "title": "状态码不符",
        "kind": "http", "start_command": [sys.executable, "server.py", "{port}"],
        "url": "http://127.0.0.1:{port}/api/todos", "expect_status": 201,
    }]
    _, package = make_package(tmp_path / "status", cases=status_cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["cases"][0]["status"] == "failed"
    assert "期望 HTTP 201，实际 200" in report["cases"][0]["reason"]

    field_cases = [{
        "id": "TC-001", "requirement_ids": ["R-001"], "title": "缺少字段",
        "kind": "http", "start_command": [sys.executable, "server.py", "{port}"],
        "url": "http://127.0.0.1:{port}/api/todos", "expect_json": "array_non_empty",
        "required_fields": ["id", "missing"],
    }]
    _, package = make_package(tmp_path / "field", cases=field_cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["cases"][0]["status"] == "failed"
    assert "缺少字段 missing" in report["cases"][0]["reason"]


def test_acceptance_strips_model_keys_and_enforces_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    target = write_target(tmp_path / "target", with_builder_tests=False)
    probe = _single_command_cases([
        sys.executable, "-c",
        "import os, sys; bad = [k for k in ('DEEPSEEK_API_KEY', 'OPENAI_API_KEY') "
        "if os.environ.get(k)]; sys.exit(1 if bad else 0)",
    ])
    _, package = make_package(tmp_path / "env", cases=probe, with_tests=False)
    report = run_acceptance(target, package)
    assert report["cases"][0]["status"] == "passed"

    slow = _single_command_cases(
        [sys.executable, "-c", "import time; time.sleep(5)"], timeout_seconds=1,
    )
    _, slow_package = make_package(tmp_path / "slow", cases=slow, with_tests=False)
    report = run_acceptance(target, slow_package)
    assert report["cases"][0]["status"] == "failed"
    assert "超时" in report["cases"][0]["reason"]


def test_acceptance_rejects_missing_target_or_package(tmp_path):
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    with pytest.raises(AcceptanceError, match="不存在"):
        run_acceptance(tmp_path / "missing", package)
    with pytest.raises(ValueError, match="缺少变更包清单"):
        run_acceptance(target, tmp_path / "missing-pkg")


def test_acceptance_report_written_to_output_dir_has_machine_readable_summary(tmp_path):
    import json

    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    out = tmp_path / "report"
    report = run_acceptance(target, package, output_dir=out)
    loaded = json.loads((out / "acceptance.json").read_text(encoding="utf-8"))
    assert loaded["complete"] is report["complete"] is True
    assert loaded["matrix_hash"] == report["matrix_hash"]
    assert {case["id"] for case in loaded["cases"]} == {"TC-001", "TC-002", "TC-003"}
    assert SPEC["requirements"][0]["id"] == "R-001"


def test_acceptance_isolates_host_python_paths_credentials_and_proxy(tmp_path, monkeypatch):
    """宿主机的 PYTHONPATH / 用户站点包 / 代理 / 密钥不得泄漏进验收子进程。"""
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "host-packages"))
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "host-venv"))
    monkeypatch.setenv("PYTHONHOME", str(tmp_path / "host-home"))
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:8080")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:8443")
    monkeypatch.setenv("ALL_PROXY", "socks5://proxy.invalid:1080")
    monkeypatch.setenv("NO_PROXY", "proxy.invalid")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("CI_DEPLOY_TOKEN", "secret")
    monkeypatch.setenv("SERVICE_PASSWORD", "secret")
    monkeypatch.setenv("CUSTOM_CREDENTIALS", "secret")
    monkeypatch.setenv("PYTHONNOUSERSITE", "")
    monkeypatch.setenv("PYTHONHASHSEED", "random")
    target = write_target(tmp_path / "target", with_builder_tests=False)
    probe = (
        "import os, sys; "
        "leaked = [k for k in ('PYTHONPATH','VIRTUAL_ENV','PYTHONHOME','HTTP_PROXY',"
        "'HTTPS_PROXY','ALL_PROXY','AWS_SECRET_ACCESS_KEY','CI_DEPLOY_TOKEN',"
        "'SERVICE_PASSWORD','CUSTOM_CREDENTIALS') if os.environ.get(k)]; "
        "wrong = (os.environ.get('NO_PROXY') != '127.0.0.1,localhost,::1' "
        "or os.environ.get('PYTHONNOUSERSITE') != '1' "
        "or os.environ.get('PYTHONHASHSEED') != '0' "
        "or os.environ.get('PYTHONDONTWRITEBYTECODE') != '1'); "
        "print('leaked=' + ','.join(leaked) + ' wrong=' + str(wrong)); "
        "sys.exit(1 if leaked or wrong else 0)"
    )
    cases = _single_command_cases([sys.executable, "-c", probe])
    _, package = make_package(tmp_path / "isolation", cases=cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["cases"][0]["status"] == "passed", report["cases"][0]["output"]


def test_acceptance_does_not_inherit_host_pythonpath_module(tmp_path, monkeypatch):
    """宿主 PYTHONPATH 下的模块在验收子进程中不可导入，避免假通过。"""
    host = tmp_path / "host-packages"
    host.mkdir()
    (host / "host_only_module.py").write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(host))
    target = write_target(tmp_path / "target", with_builder_tests=False)
    cases = _single_command_cases([
        sys.executable, "-c",
        "import importlib.util, sys; "
        "sys.exit(0 if importlib.util.find_spec('host_only_module') is None else 1)",
    ])
    _, package = make_package(tmp_path / "no-shadow", cases=cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["cases"][0]["status"] == "passed", report["cases"][0]["output"]
