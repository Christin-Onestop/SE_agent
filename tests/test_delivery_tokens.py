"""冻结测试矩阵的可移植占位符：矩阵不绑定某台机器的解释器绝对路径。"""

from __future__ import annotations

import sys

from delivery_helpers import make_package, write_target

from se_agent.delivery.acceptance import resolve_argv, run_acceptance


def test_resolve_argv_replaces_python_and_port():
    assert resolve_argv(["{python}", "-c", "print({port})"], port=8123) == [
        sys.executable, "-c", "print(8123)",
    ]
    assert resolve_argv(["{python}", "server.py", "{port}"]) == [
        sys.executable, "server.py", "{port}",
    ]


def test_command_case_resolves_python_token(tmp_path):
    target = write_target(tmp_path / "target")
    cases = [
        {
            "id": "TC-001",
            "requirement_ids": ["R-001"],
            "title": "命令用例使用当前解释器",
            "kind": "command",
            "command": ["{python}", "-c", "print('token-ok')"],
        }
    ]
    _, package = make_package(tmp_path, cases=cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["complete"] is True
    assert report["cases"][0]["status"] == "passed"
    assert "token-ok" in report["cases"][0]["output"]


def test_http_case_resolves_python_and_port_tokens(tmp_path):
    target = write_target(tmp_path / "target")
    cases = [
        {
            "id": "TC-001",
            "requirement_ids": ["R-001"],
            "title": "HTTP 用例使用当前解释器与自动端口",
            "kind": "http",
            "start_command": ["{python}", "server.py", "{port}"],
            "url": "http://127.0.0.1:{port}/api/todos",
            "expect_status": 200,
            "expect_json": "array_non_empty",
            "required_fields": ["id", "title"],
        }
    ]
    _, package = make_package(tmp_path, cases=cases, with_tests=False)
    report = run_acceptance(target, package)
    assert report["complete"] is True
    assert report["cases"][0]["status"] == "passed"
    assert report["cases"][0]["http_status"] == 200
