"""规格变更包：把规格、测试矩阵与独立验收测试一同冻结（FR-27）。

包目录结构::

    change_package/
      change_package.json   # 清单与 package_hash（唯一入口）
      spec.json / spec.md   # 冻结规格
      test_matrix.json / test.md
      tests/...             # 独立验收测试（可选）

任何文件被改动、删除或额外新增都会使 ``load_package`` 失败；实现阶段若要修改
测试，必须走 ``reapprove_package`` 生成带审批记录的新包，而不是就地改文件。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .common import content_hash, safe_relative, sha256_file, write_json
from .spec import normalize_spec, render_spec_markdown
from .test_matrix import (
    TestMatrixError,
    render_test_markdown,
    validate_test_matrix,
)

PACKAGE_VERSION = "0.1"
ARTIFACT_TYPE = "delivery_change_package"
MANIFEST_FILENAME = "change_package.json"


class ChangePackageError(ValueError):
    """规格变更包不满足冻结或完整性约束。"""


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ChangePackageError(f"{label}不能为空")
    return value.strip()


def _copy_tests(tests_dir: Path, target_root: Path) -> None:
    if tests_dir.is_symlink():
        raise ChangePackageError(f"验收测试目录不能是符号链接：{tests_dir}")
    if not tests_dir.is_dir():
        raise ChangePackageError(f"验收测试目录不存在：{tests_dir}")
    copied = 0
    for entry in sorted(tests_dir.rglob("*")):
        if entry.is_symlink():
            raise ChangePackageError(f"验收测试目录不允许符号链接：{entry}")
        if not entry.is_file():
            continue
        relative = entry.relative_to(tests_dir).as_posix()
        safe_relative(relative, label="验收测试路径", error=ChangePackageError)
        destination = target_root / "tests" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(entry.read_bytes())
        copied += 1
    if copied == 0:
        raise ChangePackageError(f"验收测试目录为空：{tests_dir}")


def _package_files(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        relative = entry.relative_to(root).as_posix()
        if relative == MANIFEST_FILENAME:
            continue
        files[relative] = sha256_file(entry)
    return files


def create_package(
    output_dir: str | Path,
    *,
    spec: dict[str, Any],
    matrix: dict[str, Any],
    approved_by: str,
    tests_dir: str | Path | None = None,
    notes: str = "",
    revisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """冻结规格、测试矩阵与测试文件，写出变更包并返回清单对象。"""
    normalized = normalize_spec(spec)
    validate_test_matrix(matrix, spec)
    approver = _text(approved_by, "approved_by（审批人）")
    if not isinstance(notes, str):
        raise ChangePackageError("notes 必须是字符串")
    revision_history = list(revisions or [])
    if not isinstance(revisions or [], list) or any(
        not isinstance(item, dict) for item in revision_history
    ):
        raise ChangePackageError("revisions 必须是对象数组")
    target = Path(output_dir)
    if target.exists():
        raise ChangePackageError(f"输出目录已存在，不会覆盖：{target}")
    target.mkdir(parents=True)

    write_json(target / "spec.json", spec)
    (target / "spec.md").write_text(render_spec_markdown(normalized), encoding="utf-8")
    write_json(target / "test_matrix.json", matrix)
    (target / "test.md").write_text(render_test_markdown(matrix, spec), encoding="utf-8")
    if tests_dir is not None:
        _copy_tests(Path(tests_dir), target)

    files = _package_files(target)
    body: dict[str, Any] = {
        "package_version": PACKAGE_VERSION,
        "artifact_type": ARTIFACT_TYPE,
        "spec_ref": {
            "spec_id": normalized["spec_id"],
            "spec_hash": normalized["spec_hash"],
        },
        "matrix_hash": matrix["matrix_hash"],
        "approved_by": approver,
        "files": files,
        "notes": notes,
        "revisions": revision_history,
    }
    manifest = {**body, "package_hash": content_hash(body)}
    write_json(target / MANIFEST_FILENAME, manifest)
    return manifest


def load_package(package_dir: str | Path) -> dict[str, Any]:
    """读取并完整校验变更包；任何哈希不一致、缺失或多余文件都会被拒绝。"""
    root = Path(package_dir)
    manifest_path = root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise ChangePackageError(f"缺少变更包清单：{manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ChangePackageError(f"变更包清单不是有效 JSON：{exc}") from exc
    if not isinstance(manifest, dict):
        raise ChangePackageError("变更包清单根节点必须是对象")
    if manifest.get("package_version") != PACKAGE_VERSION:
        raise ChangePackageError(f"package_version 必须为 {PACKAGE_VERSION}")
    if manifest.get("artifact_type") != ARTIFACT_TYPE:
        raise ChangePackageError("变更包 artifact_type 不正确")
    recorded = manifest.get("package_hash")
    body = {key: value for key, value in manifest.items() if key != "package_hash"}
    if not isinstance(recorded, str) or content_hash(body) != recorded:
        raise ChangePackageError("变更包清单哈希不匹配：包内容或审批记录可能被篡改")
    _text(manifest.get("approved_by"), "变更包 approved_by")

    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ChangePackageError("变更包清单缺少非空 files")
    for path, digest in files.items():
        safe_relative(path, label="变更包文件路径", error=ChangePackageError)
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            raise ChangePackageError(f"变更包文件哈希格式错误：{path} → {digest!r}")
    actual = _package_files(root)
    missing = sorted(set(files) - set(actual))
    extra = sorted(set(actual) - set(files))
    if missing or extra:
        raise ChangePackageError(f"变更包文件集合与清单不一致：缺失 {missing}，额外 {extra}")
    for path, digest in files.items():
        if actual[path] != digest:
            raise ChangePackageError(f"变更包文件哈希校验失败：{path}")

    try:
        spec = json.loads((root / "spec.json").read_text(encoding="utf-8-sig"))
        matrix = json.loads((root / "test_matrix.json").read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ChangePackageError(f"变更包内的规格或测试矩阵无法读取：{exc}") from exc
    normalized = normalize_spec(spec)
    try:
        validate_test_matrix(matrix, spec)
    except TestMatrixError as exc:
        raise ChangePackageError(f"变更包测试矩阵校验失败：{exc}") from exc
    ref = manifest.get("spec_ref")
    if ref != {"spec_id": normalized["spec_id"], "spec_hash": normalized["spec_hash"]}:
        raise ChangePackageError("变更包清单的规格引用与 spec.json 不一致")
    if manifest.get("matrix_hash") != matrix.get("matrix_hash"):
        raise ChangePackageError("变更包清单的测试矩阵哈希与 test_matrix.json 不一致")
    tests_dir = root / "tests"
    return {
        "root": root,
        "manifest": manifest,
        "package_hash": recorded,
        "spec": spec,
        "normalized_spec": normalized,
        "matrix": matrix,
        "tests_dir": tests_dir if tests_dir.is_dir() else None,
    }


def reapprove_package(
    package_dir: str | Path,
    new_matrix: dict[str, Any],
    output_dir: str | Path,
    *,
    approver: str,
    reason: str,
) -> dict[str, Any]:
    """测试矩阵或测试文件变化后重新冻结：生成新包并记录上一版矩阵哈希与审批理由。"""
    existing = load_package(package_dir)
    who = _text(approver, "approver（重新审批人）")
    why = _text(reason, "reason（重新审批理由）")
    try:
        validate_test_matrix(new_matrix, existing["spec"])
    except TestMatrixError as exc:
        raise ChangePackageError(f"新的测试矩阵不满足冻结要求：{exc}") from exc
    previous_hash = existing["matrix"]["matrix_hash"]
    if new_matrix["matrix_hash"] == previous_hash:
        raise ChangePackageError("测试矩阵没有变化，无需重新审批")
    revisions = list(existing["manifest"].get("revisions", []))
    revisions.append({
        "previous_matrix_hash": previous_hash,
        "new_matrix_hash": new_matrix["matrix_hash"],
        "approver": who,
        "reason": why,
    })
    tests_dir = existing["tests_dir"] if existing["tests_dir"] and any(
        entry.is_file() for entry in existing["tests_dir"].rglob("*")
    ) else None
    return create_package(
        output_dir,
        spec=existing["spec"],
        matrix=new_matrix,
        approved_by=who,
        tests_dir=tests_dir,
        notes=existing["manifest"].get("notes", ""),
        revisions=revisions,
    )
