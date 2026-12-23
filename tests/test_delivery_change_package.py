from __future__ import annotations

import copy
import json

import pytest
from delivery_helpers import SPEC, default_cases, make_package

from se_agent.delivery.change_package import (
    ChangePackageError,
    create_package,
    load_package,
    reapprove_package,
)
from se_agent.delivery.test_matrix import TestMatrixError, build_test_matrix


def test_create_and_load_package_round_trip(tmp_path):
    matrix, package = make_package(tmp_path)
    loaded = load_package(package)
    assert loaded["package_hash"] == loaded["manifest"]["package_hash"]
    assert loaded["matrix"]["matrix_hash"] == matrix["matrix_hash"]
    assert loaded["manifest"]["spec_ref"]["spec_id"] == matrix["spec_ref"]["spec_id"]
    assert "spec.md" in loaded["manifest"]["files"]
    assert "test.md" in loaded["manifest"]["files"]
    assert "test_matrix.json" in loaded["manifest"]["files"]
    assert "tests/acceptance/test_todos.py" in loaded["manifest"]["files"]
    assert (package / "test.md").is_file()
    assert "测试矩阵（冻结）" in (package / "test.md").read_text(encoding="utf-8")
    assert "规格内容哈希" in (package / "spec.md").read_text(encoding="utf-8")


def test_load_rejects_modified_package_file(tmp_path):
    _, package = make_package(tmp_path)
    target = package / "tests" / "acceptance" / "test_todos.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n# 被修改\n", encoding="utf-8")
    with pytest.raises(ChangePackageError, match="哈希校验失败"):
        load_package(package)


def test_load_rejects_modified_manifest_and_extra_file(tmp_path):
    _, package = make_package(tmp_path)
    manifest_path = package / "change_package.json"
    original = manifest_path.read_text(encoding="utf-8")
    manifest = json.loads(original)
    manifest["approved_by"] = "别人"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ChangePackageError, match="清单哈希不匹配"):
        load_package(package)

    manifest_path.write_text(original, encoding="utf-8")
    (package / "sneaky.txt").write_text("extra", encoding="utf-8")
    with pytest.raises(ChangePackageError, match="文件集合与清单不一致"):
        load_package(package)


def test_create_rejects_existing_output_dir_and_mismatched_spec(tmp_path):
    _, package = make_package(tmp_path)
    matrix = build_test_matrix(SPEC, default_cases(), approved_by="D")
    with pytest.raises(ChangePackageError, match="已存在"):
        create_package(package, spec=SPEC, matrix=matrix, approved_by="D")

    changed = copy.deepcopy(SPEC)
    changed["title"] = "另一个规格"
    with pytest.raises(TestMatrixError, match="规格已变更"):
        create_package(tmp_path / "other", spec=changed, matrix=matrix, approved_by="D")


def test_reapprove_records_history_and_requires_real_change(tmp_path):
    old_matrix, package = make_package(tmp_path)
    new_cases = default_cases()
    new_cases[2]["title"] = "错误提示（补充边界）"
    new_cases.append({
        "id": "TC-004", "requirement_ids": ["R-003"], "title": "人工复核页面提示",
        "kind": "manual", "instructions": "打开页面确认错误提示文案可见。",
    })
    new_matrix = build_test_matrix(SPEC, new_cases, approved_by="D")

    with pytest.raises(ChangePackageError, match="理由"):
        reapprove_package(package, new_matrix, tmp_path / "bad", approver="D", reason="  ")
    with pytest.raises(ChangePackageError, match="没有变化"):
        reapprove_package(package, old_matrix, tmp_path / "same", approver="D", reason="调整")

    new_package = tmp_path / "pkg-v2"
    manifest = reapprove_package(
        package, new_matrix, new_package, approver="A", reason="实现阶段补充边界用例",
    )
    assert manifest["revisions"] == [{
        "previous_matrix_hash": old_matrix["matrix_hash"],
        "new_matrix_hash": new_matrix["matrix_hash"],
        "approver": "A",
        "reason": "实现阶段补充边界用例",
    }]
    loaded = load_package(new_package)
    assert loaded["matrix"]["matrix_hash"] == new_matrix["matrix_hash"]
    assert (new_package / "tests" / "acceptance" / "test_todos.py").is_file()
    # 旧包不受影响，历史仍可核对。
    assert load_package(package)["matrix"]["matrix_hash"] == old_matrix["matrix_hash"]


def test_reapprove_rejects_matrix_for_another_spec(tmp_path):
    _, package = make_package(tmp_path)
    changed = copy.deepcopy(SPEC)
    changed["requirements"][0]["acceptance"] += "（改）"
    foreign = build_test_matrix(changed, default_cases(), approved_by="D")
    with pytest.raises(ChangePackageError, match="规格已变更"):
        reapprove_package(package, foreign, tmp_path / "other", approver="D", reason="换规格")
