from __future__ import annotations

import json
import stat
import zipfile

import pytest
from delivery_helpers import BROKEN_APP_SOURCE, make_package, rewrite_zip, write_target

from se_agent.delivery.acceptance import run_acceptance
from se_agent.delivery.change_package import ChangePackageError
from se_agent.delivery.common import sha256_file
from se_agent.delivery.manifest import ManifestError, build_manifest, verify_manifest
from se_agent.delivery.verify import (
    VerificationError,
    export_package,
    verify_package,
)


def _flow(tmp_path, *, broken: bool = False, frozen: bool = False):
    target = write_target(tmp_path / "target", broken=broken)
    frozen_files = None
    if frozen:
        frozen_files = {"tests/test_builder.py": sha256_file(target / "tests" / "test_builder.py")}
    matrix, package = make_package(tmp_path, frozen_files=frozen_files)
    report_dir = tmp_path / "report"
    acceptance = run_acceptance(target, package, output_dir=report_dir)
    zip_path = tmp_path / "delivery.zip"
    exported = export_package(target, zip_path)
    return {
        "target": target,
        "matrix": matrix,
        "package": package,
        "acceptance": acceptance,
        "acceptance_path": report_dir / "acceptance.json",
        "zip": zip_path,
        "export": exported,
    }


def test_export_and_verify_clean_package_round_trip(tmp_path):
    flow = _flow(tmp_path)
    manifest = verify_manifest(flow["target"])
    assert flow["export"]["root_hash"] == manifest["root_hash"]
    assert flow["export"]["files"] == len(manifest["files"]) + 1
    assert flow["export"]["zip_hash"].startswith("sha256:")

    out = tmp_path / "verify-out"
    report = verify_package(
        flow["zip"], flow["package"], recorded_acceptance=flow["acceptance_path"], output_dir=out,
    )
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["manifest"]["ok"] is True
    assert report["manifest"]["root_hash"] == manifest["root_hash"]
    assert report["manifest"]["differences"] == []
    assert report["frozen_files"]["ok"] is True
    assert report["acceptance"]["complete"] is True
    assert report["acceptance"]["status"] == "passed"
    assert report["recorded_acceptance"]["provided"] is True
    assert report["recorded_acceptance"]["match"] is True
    assert report["recorded_acceptance"]["mismatches"] == []
    assert (out / "verification.json").is_file()
    assert (out / "reverify" / "acceptance.json").is_file()
    assert (out / "reverify" / "logs" / "TC-001.log").is_file()
    stored = json.loads((out / "verification.json").read_text(encoding="utf-8"))
    assert stored["ok"] is True


def test_verify_detects_modified_file_in_zip(tmp_path):
    flow = _flow(tmp_path)
    tampered = rewrite_zip(
        flow["zip"], tmp_path / "tampered.zip",
        replace={"app.py": b"print('hacked')\n"},
    )
    report = verify_package(
        tampered, flow["package"], recorded_acceptance=flow["acceptance_path"],
    )
    assert report["ok"] is False
    assert report["manifest"]["ok"] is False
    assert report["manifest"]["differences"] == [{"kind": "modified", "path": "app.py"}]
    assert "修改 app.py" in report["manifest"]["error"]
    # 清单不一致时不执行被篡改的代码。
    assert report["acceptance"] is None
    assert "修改 app.py" in " ".join(report["errors"])
    assert report["recorded_acceptance"]["match"] is False


def test_verify_detects_missing_and_extra_files(tmp_path):
    flow = _flow(tmp_path)
    tampered = rewrite_zip(
        flow["zip"], tmp_path / "changed.zip",
        remove={"server.py"}, extra={"backdoor.py": b"print('evil')\n"},
    )
    report = verify_package(tampered, flow["package"])
    assert report["ok"] is False
    kinds = {(item["kind"], item["path"]) for item in report["manifest"]["differences"]}
    assert ("missing", "server.py") in kinds
    assert ("extra", "backdoor.py") in kinds
    assert report["acceptance"] is None
    assert report["recorded_acceptance"]["provided"] is False
    assert report["recorded_acceptance"]["match"] is None


def test_verify_detects_tampered_manifest(tmp_path):
    flow = _flow(tmp_path)
    manifest = json.loads((flow["target"] / "manifest.json").read_text(encoding="utf-8"))
    manifest["root_hash"] = "sha256:" + "0" * 64
    tampered = rewrite_zip(
        flow["zip"], tmp_path / "bad-manifest.zip",
        replace={"manifest.json": json.dumps(manifest, ensure_ascii=False).encode("utf-8")},
    )
    report = verify_package(tampered, flow["package"])
    assert report["ok"] is False
    assert report["manifest"]["ok"] is False
    assert "根哈希不匹配" in report["manifest"]["error"]
    assert report["manifest"]["differences"] == [
        {"kind": "manifest_tampered", "path": "manifest.json"}
    ]
    assert report["acceptance"] is None


def test_verify_detects_frozen_test_modified_with_rebuilt_manifest(tmp_path):
    flow = _flow(tmp_path, frozen=True)
    target = flow["target"]
    (target / "tests" / "test_builder.py").write_text(
        "def test_builder_own_filter():\n    assert True\n", encoding="utf-8"
    )
    build_manifest(target)
    rebuilt = export_package(target, tmp_path / "rebuilt.zip")
    report = verify_package(
        rebuilt["zip_path"], flow["package"], recorded_acceptance=flow["acceptance_path"],
    )
    # 重建后的清单自洽，但冻结的测试文件哈希与变更包不一致。
    assert report["manifest"]["ok"] is True
    assert report["frozen_files"]["ok"] is False
    assert report["frozen_files"]["violations"] == ["冻结文件被修改：tests/test_builder.py"]
    assert report["acceptance"] is None
    assert report["ok"] is False
    assert "冻结文件被修改" in " ".join(report["errors"])
    assert report["recorded_acceptance"]["match"] is False


def test_verify_fails_when_clean_rerun_finds_failure_and_compares_record(tmp_path):
    flow = _flow(tmp_path)
    target = flow["target"]
    (target / "app.py").write_text(BROKEN_APP_SOURCE, encoding="utf-8")
    build_manifest(target)
    broken_zip = export_package(target, tmp_path / "broken.zip")
    without_record = verify_package(broken_zip["zip_path"], flow["package"])
    assert without_record["manifest"]["ok"] is True
    assert without_record["acceptance"]["status"] == "failed"
    assert without_record["ok"] is False
    assert any("复验未通过" in error for error in without_record["errors"])
    failed_ids = [
        case["id"] for case in without_record["acceptance"]["cases"] if case["status"] == "failed"
    ]
    assert failed_ids == ["TC-002"]

    with_record = verify_package(
        broken_zip["zip_path"], flow["package"], recorded_acceptance=flow["acceptance_path"],
    )
    assert with_record["ok"] is False
    assert with_record["recorded_acceptance"]["match"] is False
    mismatches = " ".join(with_record["recorded_acceptance"]["mismatches"])
    assert "交付清单根哈希与验收记录不一致" in mismatches
    assert "TC-002 状态不一致" in mismatches
    assert "验收结论不一致" in mismatches


def test_verify_detects_modified_recorded_acceptance(tmp_path):
    flow = _flow(tmp_path)
    record = json.loads(flow["acceptance_path"].read_text(encoding="utf-8"))
    for case in record["cases"]:
        if case["id"] == "TC-002":
            case["status"] = "failed"
    record["complete"] = False
    record["status"] = "failed"
    tampered_record = tmp_path / "tampered-acceptance.json"
    tampered_record.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    report = verify_package(
        flow["zip"], flow["package"], recorded_acceptance=tampered_record,
    )
    assert report["manifest"]["ok"] is True
    assert report["frozen_files"]["ok"] is True
    assert report["acceptance"]["complete"] is True  # 干净复验仍然通过
    assert report["recorded_acceptance"]["match"] is False
    mismatches = " ".join(report["recorded_acceptance"]["mismatches"])
    assert "验收结论不一致" in mismatches
    assert "TC-002 状态不一致" in mismatches
    assert report["ok"] is False


def test_verify_rejects_tampered_change_package(tmp_path):
    flow = _flow(tmp_path)
    package_test = flow["package"] / "tests" / "acceptance" / "test_todos.py"
    package_test.write_text(
        package_test.read_text(encoding="utf-8") + "\n# 篡改\n", encoding="utf-8"
    )
    with pytest.raises(ChangePackageError, match="哈希校验失败"):
        verify_package(flow["zip"], flow["package"])
    with pytest.raises(ChangePackageError, match="哈希校验失败"):
        run_acceptance(flow["target"], flow["package"])


def test_verify_rejects_zip_path_traversal_symlink_and_missing_archive(tmp_path):
    _, package = make_package(tmp_path)
    traversal = tmp_path / "traversal.zip"
    with zipfile.ZipFile(traversal, "w") as archive:
        archive.writestr("../evil.txt", b"escape")
    with pytest.raises(VerificationError, match="越界"):
        verify_package(traversal, package)

    symlink = tmp_path / "symlink.zip"
    with zipfile.ZipFile(symlink, "w") as archive:
        info = zipfile.ZipInfo("link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, b"../outside")
    with pytest.raises(VerificationError, match="符号链接"):
        verify_package(symlink, package)

    with pytest.raises(VerificationError, match="找不到交付包"):
        verify_package(tmp_path / "missing.zip", package)


def test_export_package_rejects_tampered_target(tmp_path):
    target = write_target(tmp_path / "target")
    (target / "app.py").write_text(BROKEN_APP_SOURCE, encoding="utf-8")
    with pytest.raises(ManifestError, match="哈希校验失败"):
        export_package(target, tmp_path / "out.zip")


def test_verify_rejects_stale_acceptance_record_from_reapproved_package(tmp_path):
    """矩阵哈希相同但变更包已重新审批：旧验收记录必须判为不一致。"""
    flow = _flow(tmp_path)
    stale = json.loads(flow["acceptance_path"].read_text(encoding="utf-8"))
    stale["package_hash"] = "sha256:" + "0" * 64
    report = verify_package(flow["zip"], flow["package"], recorded_acceptance=stale)
    assert report["ok"] is False
    assert report["recorded_acceptance"]["match"] is False
    assert any("冻结变更包" in item for item in report["recorded_acceptance"]["mismatches"])


def test_verify_rejects_acceptance_record_with_wrong_type_or_version(tmp_path):
    flow = _flow(tmp_path)
    stale = json.loads(flow["acceptance_path"].read_text(encoding="utf-8"))
    stale["artifact_type"] = "delivery_evidence_report"
    stale["acceptance_version"] = "9.9"
    report = verify_package(flow["zip"], flow["package"], recorded_acceptance=stale)
    mismatches = report["recorded_acceptance"]["mismatches"]
    assert report["ok"] is False
    assert any("artifact_type" in item for item in mismatches)
    assert any("版本" in item for item in mismatches)
