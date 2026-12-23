"""C 线导出包（package.py）与 D 线干净复验（verify.py）的互操作与诚实边界。

两者共用 ``manifest.json`` 作为比对基准：C 线负责固化产物，D 线负责在其之上重跑验收。
"""

from __future__ import annotations

from delivery_helpers import make_package, write_target

from se_agent.delivery.acceptance import run_acceptance
from se_agent.delivery.package import extract_and_verify, package_zip
from se_agent.delivery.verify import export_package, verify_package


def test_d_export_zip_can_be_extracted_by_c_package_module(tmp_path):
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path, with_tests=False)
    zip_path = tmp_path / "delivery.zip"
    exported = export_package(target, zip_path)
    manifest = extract_and_verify(zip_path, tmp_path / "extracted")
    assert manifest["root_hash"] == exported["root_hash"]
    assert "app.py" in manifest["files"]
    assert (tmp_path / "extracted" / "manifest.json").is_file()


def test_c_package_zip_reruns_acceptance_but_records_hash_change(tmp_path):
    """C 线 zip 多了 package.json，清单根哈希变化须被记录比对如实指出。"""
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    run_acceptance(target, package, output_dir=tmp_path / "acceptance")
    zip_path = tmp_path / "c-line.zip"
    package_zip(target, zip_path)

    report = verify_package(
        zip_path, package,
        recorded_acceptance=tmp_path / "acceptance" / "acceptance.json",
    )
    assert report["manifest"]["ok"] is True
    assert report["frozen_files"]["ok"] is True
    assert report["acceptance"] is not None
    assert report["acceptance"]["complete"] is True
    # 导出包新增 package.json 后根哈希不同：D 的复验不静默接受，记录比对如实失败。
    assert report["recorded_acceptance"]["match"] is False
    assert any("根哈希" in item for item in report["recorded_acceptance"]["mismatches"])
    assert report["ok"] is False
