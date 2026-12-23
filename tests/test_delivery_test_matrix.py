from __future__ import annotations

import copy

import pytest
from delivery_helpers import SPEC, default_cases

from se_agent.delivery.common import content_hash, sha256_file
from se_agent.delivery.spec import SpecError, normalize_spec, render_spec_markdown
from se_agent.delivery.test_matrix import (
    TestMatrixError,
    build_test_matrix,
    generate_cases,
    matrix_hash,
    render_test_markdown,
    validate_test_matrix,
)


def _matrix(cases=None, **kwargs):
    return build_test_matrix(SPEC, default_cases() if cases is None else cases,
                             approved_by="D", **kwargs)


def test_build_and_validate_matrix_binds_spec_and_cases():
    matrix = _matrix()
    assert matrix["matrix_hash"].startswith("sha256:")
    assert matrix["matrix_hash"] == matrix_hash(matrix)
    normalized = normalize_spec(SPEC)
    assert matrix["spec_ref"] == {
        "spec_id": normalized["spec_id"], "spec_hash": normalized["spec_hash"],
    }
    assert validate_test_matrix(matrix, SPEC) is matrix
    assert [case["id"] for case in matrix["cases"]] == ["TC-001", "TC-002", "TC-003"]
    assert matrix["cases"][0]["method"] == "GET"
    assert matrix["cases"][0]["expect_status"] == 200


def test_validate_rejects_changed_spec():
    matrix = _matrix()
    changed = copy.deepcopy(SPEC)
    changed["requirements"][0]["acceptance"] += "（已修改）"
    with pytest.raises(TestMatrixError, match="规格已变更"):
        validate_test_matrix(matrix, changed)


def test_validate_rejects_tampered_matrix_content():
    matrix = _matrix()
    tampered = copy.deepcopy(matrix)
    tampered["cases"][0]["title"] = "被篡改的标题"
    with pytest.raises(TestMatrixError, match="哈希校验失败"):
        validate_test_matrix(tampered, SPEC)


def test_build_rejects_unknown_requirement_duplicate_and_empty_cases():
    cases = default_cases()
    cases[0]["requirement_ids"] = ["R-999"]
    with pytest.raises(TestMatrixError, match="不存在的需求"):
        _matrix(cases)

    duplicate = default_cases()
    duplicate[1]["id"] = duplicate[0]["id"]
    with pytest.raises(TestMatrixError, match="编号重复"):
        _matrix(duplicate)

    with pytest.raises(TestMatrixError, match="至少一个"):
        _matrix([])


def test_build_rejects_unknown_fields_and_invalid_http_case():
    typo = default_cases()
    typo[0]["expect_stauts"] = 200
    with pytest.raises(TestMatrixError, match="未声明字段"):
        _matrix(typo)

    post = default_cases()
    post[0]["method"] = "POST"
    with pytest.raises(TestMatrixError, match="只支持只读 GET"):
        _matrix(post)

    relative = default_cases()
    relative[0]["url"] = "/api/todos"
    with pytest.raises(TestMatrixError, match="http://"):
        _matrix(relative)

    bad_id = default_cases()
    bad_id[0]["id"] = "CASE-1"
    with pytest.raises(TestMatrixError, match="编号格式错误"):
        _matrix(bad_id)


def test_frozen_files_must_be_relative_and_hashed():
    with pytest.raises(TestMatrixError, match="规范相对路径"):
        _matrix(frozen_files={"../escape.py": "sha256:" + "0" * 64})
    with pytest.raises(TestMatrixError, match="哈希格式错误"):
        _matrix(frozen_files={"tests/test_x.py": "abc"})
    matrix = _matrix(frozen_files={"tests/test_x.py": "sha256:" + "a" * 64})
    assert matrix["frozen_files"] == {"tests/test_x.py": "sha256:" + "a" * 64}


def test_generate_cases_with_runtime_builds_http_and_command_cases():
    runtime = {
        "start_command": ["python", "server.py", "{port}"],
        "base_url": "http://127.0.0.1:{port}",
        "http_paths": {"R-001": "/api/todos"},
        "required_fields": {"R-001": ["id", "title"]},
        "test_command": ["python", "-m", "pytest", "tests/acceptance", "-q"],
    }
    cases = generate_cases(SPEC, runtime)
    assert [case["kind"] for case in cases] == ["http", "command"]
    assert cases[0]["requirement_ids"] == ["R-001"]
    assert cases[0]["url"] == "http://127.0.0.1:{port}/api/todos"
    assert cases[0]["required_fields"] == ["id", "title"]
    assert cases[1]["requirement_ids"] == ["R-002", "R-003"]
    matrix = build_test_matrix(SPEC, cases, approved_by="D")
    assert validate_test_matrix(matrix, SPEC) is matrix


def test_generate_cases_defaults_to_manual_and_renders_markdown():
    cases = generate_cases(SPEC)
    assert [case["kind"] for case in cases] == ["manual", "manual", "manual"]
    matrix = build_test_matrix(SPEC, cases, approved_by="D", notes="人工核验草稿")
    markdown = render_test_markdown(matrix, SPEC)
    assert "测试矩阵（冻结）" in markdown
    assert "TC-001" in markdown
    assert "人工核验" in markdown
    assert matrix["matrix_hash"] in markdown


def test_render_test_markdown_lists_execution_and_frozen_files(tmp_path):
    frozen_file = tmp_path / "frozen_test.py"
    frozen_file.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    matrix = _matrix(frozen_files={"tests/frozen_test.py": sha256_file(frozen_file)})
    markdown = render_test_markdown(matrix, SPEC)
    assert "HTTP" in markdown and "GET http://127.0.0.1:{port}/api/todos" in markdown
    assert "tests/frozen_test.py" in markdown
    assert "重新审批" in markdown


def test_normalize_spec_accepts_contract_shape_and_rejects_bad_input():
    contract = {
        "schema_version": "0.1",
        "project": {"project_id": "p1", "project_name": "示例"},
        "spec": {"spec_id": "DS-1", "spec_version": 1, "title": "示例规格"},
        "requirements": [
            {"id": "R-001", "priority": "Must", "description": "做一件事", "acceptance": "能看到结果"},
        ],
        "constraints": ["模拟数据"],
    }
    normalized = normalize_spec(contract)
    assert normalized["format"] == "contract-0.1"
    assert normalized["spec_id"] == "DS-1"
    assert normalized["spec_hash"] == content_hash(contract)
    matrix = build_test_matrix(
        contract,
        [{"id": "TC-001", "requirement_ids": ["R-001"], "title": "人工检查", "kind": "manual",
          "instructions": "打开页面确认能看到结果"}],
        approved_by="D",
    )
    assert matrix["spec_ref"]["spec_id"] == "DS-1"

    with pytest.raises(SpecError, match="需求编号重复"):
        normalize_spec({**SPEC, "requirements": [SPEC["requirements"][0], SPEC["requirements"][0]]})
    with pytest.raises(SpecError, match="引用了不存在的需求"):
        normalize_spec({**SPEC, "modules": [{"id": "MOD-X", "requirement_ids": ["R-404"]}]})
    assert "## 需求与验收条件" in render_spec_markdown(normalize_spec(SPEC))
