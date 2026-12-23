"""导出交付包并在干净临时目录离线复验（T3.2/T3.3）。

复验链路：解压到全新临时目录 → 对照 manifest 逐文件核对（列出被修改/缺失/新增）→
核对冻结文件 → 按冻结测试矩阵重跑验收 → 与原始验收记录逐用例比对。
任何篡改、清单重建或结论不一致都会使 ``ok=False`` 并给出差异，不执行被篡改的代码。
"""

from __future__ import annotations

import json
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from .acceptance import ACCEPTANCE_VERSION, run_acceptance
from .change_package import load_package
from .common import sha256_file, write_json
from .manifest import (
    MANIFEST_FILENAME,
    ManifestError,
    compute_files,
    root_hash,
    verify_manifest,
)

VERIFY_VERSION = "0.1"
ARTIFACT_TYPE = "delivery_verification"
MAX_DIFF_ITEMS = 50


class VerificationError(ValueError):
    """导出包无法读取、格式非法或输入不合法。"""


def export_package(target_dir: str | Path, zip_path: str | Path) -> dict[str, Any]:
    """校验交付目录清单并打成确定性 zip；返回包哈希与清单根哈希。"""
    target = Path(target_dir)
    manifest = verify_manifest(target)
    for entry in target.rglob("*"):
        if entry.is_symlink():
            raise VerificationError(f"交付目录不允许包含符号链接：{entry}")
    files = sorted([MANIFEST_FILENAME, *manifest["files"]])
    destination = Path(zip_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative in files:
            data = (target / relative).read_bytes()
            info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return {
        "zip_path": str(destination),
        "zip_hash": sha256_file(destination),
        "root_hash": manifest["root_hash"],
        "files": len(files),
    }


def _safe_extract(zip_path: Path, destination: Path) -> None:
    root = destination.resolve()
    try:
        with zipfile.ZipFile(zip_path) as archive:
            seen: set[str] = set()
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if "\\" in name or ":" in name:
                    raise VerificationError(f"压缩包包含非法路径：{name!r}")
                pure = PurePosixPath(name)
                if pure.is_absolute() or ".." in pure.parts:
                    raise VerificationError(f"压缩包路径越界：{name!r}")
                if name in seen:
                    raise VerificationError(f"压缩包包含重复条目：{name}")
                seen.add(name)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise VerificationError(f"压缩包不允许符号链接：{name}")
                target = destination.joinpath(*pure.parts)
                if not target.resolve().is_relative_to(root):
                    raise VerificationError(f"压缩包路径越界：{name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    except (zipfile.BadZipFile, OSError) as exc:
        raise VerificationError(f"无法解压交付包：{exc}") from exc


def _compare_manifest(root: Path) -> dict[str, Any]:
    manifest_path = root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {
            "ok": False,
            "error": "缺少交付物清单：manifest.json",
            "differences": [{"kind": "missing", "path": MANIFEST_FILENAME}],
            "root_hash": None,
            "file_count": 0,
        }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict) \
                or not manifest["files"]:
            raise ValueError("manifest 缺少有效 files")
        recorded_root = manifest.get("root_hash")
        if root_hash(manifest["files"]) != recorded_root:
            return {
                "ok": False,
                "error": "清单根哈希不匹配：manifest.json 可能被篡改",
                "differences": [{"kind": "manifest_tampered", "path": MANIFEST_FILENAME}],
                "root_hash": recorded_root,
                "file_count": 0,
            }
    except (UnicodeError, ValueError, ManifestError) as exc:
        return {
            "ok": False,
            "error": f"交付物清单无效：{exc}",
            "differences": [{"kind": "manifest_invalid", "path": MANIFEST_FILENAME}],
            "root_hash": None,
            "file_count": 0,
        }
    try:
        actual = compute_files(root)
    except ManifestError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "differences": [],
            "root_hash": recorded_root,
            "file_count": 0,
        }
    manifest_files = manifest["files"]
    differences: list[dict[str, str]] = []
    for path in sorted(set(manifest_files) | set(actual)):
        if path not in actual:
            differences.append({"kind": "missing", "path": path})
        elif path not in manifest_files:
            differences.append({"kind": "extra", "path": path})
        elif actual[path] != manifest_files[path]:
            differences.append({"kind": "modified", "path": path})
    summary = sum(1 for item in differences if item["kind"] == "modified")
    truncated = len(differences) > MAX_DIFF_ITEMS
    if differences:
        labels = {"modified": "修改", "missing": "缺失", "extra": "新增"}
        detail = "、".join(
            f"{labels[item['kind']]} {item['path']}" for item in differences[:MAX_DIFF_ITEMS]
        )
        error = f"交付物与清单不一致（{len(differences)} 项，其中修改 {summary} 项）：{detail}"
        if truncated:
            error += " 等"
    else:
        error = ""
    return {
        "ok": not differences,
        "error": error,
        "differences": differences,
        "root_hash": recorded_root,
        "file_count": len(actual),
    }


def _frozen_check(root: Path, matrix: dict[str, Any]) -> dict[str, Any]:
    violations: list[str] = []
    for path, expected in matrix.get("frozen_files", {}).items():
        candidate = root / path
        if not candidate.is_file():
            violations.append(f"冻结文件缺失：{path}")
        elif sha256_file(candidate) != expected:
            violations.append(f"冻结文件被修改：{path}")
    return {"ok": not violations, "violations": violations}


def _load_recorded(recorded: Any) -> dict[str, Any] | None:
    if recorded is None:
        return None
    if isinstance(recorded, dict):
        return recorded
    path = Path(recorded)
    if not path.is_file():
        raise VerificationError(f"找不到验收记录：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise VerificationError(f"验收记录不是有效 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise VerificationError("验收记录根节点必须是对象")
    return data


def _compare_recorded(
    recorded: dict[str, Any], reverified: dict[str, Any], matrix: dict[str, Any],
    package_hash: str,
) -> dict[str, Any]:
    mismatches: list[str] = []
    if recorded.get("artifact_type") != "delivery_acceptance":
        mismatches.append("验收记录的 artifact_type 不是 delivery_acceptance（可能不是验收证据）")
    if recorded.get("acceptance_version") != ACCEPTANCE_VERSION:
        mismatches.append(
            f"验收记录版本不是 {ACCEPTANCE_VERSION}（不同版本的判定口径不可直接比对）"
        )
    if recorded.get("package_hash") != package_hash:
        mismatches.append(
            "验收记录绑定的冻结变更包与当前不一致（重新审批后须重跑验收）"
        )
    if recorded.get("matrix_hash") != matrix["matrix_hash"]:
        mismatches.append("验收记录的测试矩阵哈希与当前冻结矩阵不一致")
    recorded_root = recorded.get("target_manifest_root_hash")
    if recorded_root != reverified["target_manifest_root_hash"]:
        mismatches.append("交付清单根哈希与验收记录不一致（验收后文件或清单被改动）")
    recorded_cases = {
        item["id"]: item.get("status")
        for item in recorded.get("cases", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    reverified_cases = {item["id"]: item["status"] for item in reverified["cases"]}
    for case_id, status in reverified_cases.items():
        previous = recorded_cases.get(case_id)
        if previous != status:
            mismatches.append(f"{case_id} 状态不一致：验收记录为 {previous!r}，复验为 {status!r}")
    unknown = sorted(set(recorded_cases) - set(reverified_cases))
    if unknown:
        mismatches.append(f"验收记录包含当前矩阵中不存在的用例：{', '.join(unknown)}")
    if recorded.get("complete") != reverified["complete"]:
        mismatches.append(
            f"验收结论不一致：验收记录 complete={recorded.get('complete')!r}，"
            f"复验 complete={reverified['complete']!r}"
        )
    return {"provided": True, "match": not mismatches, "mismatches": mismatches}


def verify_package(
    zip_path: str | Path,
    package_dir: str | Path,
    *,
    recorded_acceptance: str | Path | dict[str, Any] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """在干净临时目录复验交付包，返回报告；不修改压缩包或变更包。"""
    archive = Path(zip_path)
    if not archive.is_file():
        raise VerificationError(f"找不到交付包：{archive}")
    package = load_package(package_dir)
    matrix = package["matrix"]
    recorded = _load_recorded(recorded_acceptance)
    zip_hash = sha256_file(archive)
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="se-agent-verify-") as temp:
        root = Path(temp) / "work"
        root.mkdir()
        _safe_extract(archive, root)
        manifest_report = _compare_manifest(root)
        frozen_report = _frozen_check(root, matrix)
        acceptance: dict[str, Any] | None = None
        recorded_report: dict[str, Any] = {
            "provided": recorded is not None,
            "match": None,
            "mismatches": [],
        }
        if not manifest_report["ok"]:
            errors.append(manifest_report["error"])
            if recorded is not None:
                recorded_report.update(match=False, mismatches=["清单校验失败，未执行复验"])
        elif not frozen_report["ok"]:
            errors.extend(frozen_report["violations"])
            if recorded is not None:
                recorded_report.update(match=False, mismatches=["冻结文件校验失败，未执行复验"])
        else:
            output = Path(output_dir) / "reverify" if output_dir is not None else None
            acceptance = run_acceptance(root, package_dir, output_dir=output)
            if not acceptance["complete"]:
                summary = acceptance["summary"]
                errors.append(
                    f"复验未通过：{summary['passed']}/{summary['total']} 通过，"
                    f"失败 {summary['failed']}，未执行 {summary['not_run']}"
                )
            if recorded is not None:
                recorded_report = _compare_recorded(
                    recorded, acceptance, matrix, package["package_hash"]
                )
                if not recorded_report["match"]:
                    errors.extend(recorded_report["mismatches"])
        ok = (
            manifest_report["ok"]
            and frozen_report["ok"]
            and acceptance is not None
            and acceptance["complete"]
            and (recorded is None or bool(recorded_report["match"]))
        )
    report: dict[str, Any] = {
        "verify_version": VERIFY_VERSION,
        "artifact_type": ARTIFACT_TYPE,
        "ok": ok,
        "reverified_at": datetime.now(timezone.utc).isoformat(),
        "package_zip": {"path": str(archive), "zip_hash": zip_hash},
        "change_package_hash": package["package_hash"],
        "matrix_hash": matrix["matrix_hash"],
        "manifest": manifest_report,
        "frozen_files": frozen_report,
        "recorded_acceptance": recorded_report,
        "acceptance": acceptance,
        "errors": errors,
    }
    if output_dir is not None:
        write_json(Path(output_dir) / "verification.json", report)
    return report
