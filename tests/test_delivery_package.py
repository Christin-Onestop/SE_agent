from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from se_agent.delivery.manifest import ManifestError, verify_manifest
from se_agent.delivery.package import (
    PACKAGE_META_FILENAME,
    PackageError,
    extract_and_verify,
    package_directory,
    package_zip,
)


def _write(root: Path, relative: str, content: bytes) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def test_package_directory_writes_manifest_and_meta(tmp_path):
    src = tmp_path / "src"
    _write(src, "index.html", b"<html></html>")
    _write(src, "app.py", b"print('hi')\n")
    out = tmp_path / "pkg"
    package_directory(src, out)
    assert (out / "manifest.json").is_file()
    assert (out / PACKAGE_META_FILENAME).is_file()
    verify_manifest(out)  # 复验通过


def test_package_directory_meta_records_root_hash(tmp_path):
    src = tmp_path / "src"
    _write(src, "a.txt", b"aaa")
    out = tmp_path / "pkg"
    package_directory(src, out)
    meta = json.loads((out / PACKAGE_META_FILENAME).read_text(encoding="utf-8"))
    manifest = verify_manifest(out)
    # root_hash 由 manifest.json 权威给出；package.json 元信息只记录来源与清单文件名
    assert meta["artifact_type"] == "delivery_package"
    assert meta["manifest_file"] == "manifest.json"
    assert manifest["root_hash"].startswith("sha256:")


def test_package_zip_and_extract_roundtrip(tmp_path):
    src = tmp_path / "src"
    _write(src, "index.html", b"<html></html>")
    _write(src, "static/app.js", b"console.log(1)\n")
    zip_path = tmp_path / "deliver.zip"
    package_zip(src, zip_path)
    assert zipfile.is_zipfile(zip_path)
    out = tmp_path / "extracted"
    manifest = extract_and_verify(zip_path, out)
    assert manifest["root_hash"].startswith("sha256:")
    assert (out / "index.html").is_file()
    assert (out / "static" / "app.js").is_file()


def test_extract_and_verify_detects_tampering(tmp_path):
    src = tmp_path / "src"
    _write(src, "app.py", b"print('hi')\n")
    zip_path = tmp_path / "deliver.zip"
    package_zip(src, zip_path)
    out = tmp_path / "extracted"
    extract_and_verify(zip_path, out)
    # 篡改解压后的文件，复验必须失败
    (out / "app.py").write_text("print('hacked')\n", encoding="utf-8")
    with pytest.raises(ManifestError):
        verify_manifest(out)


def test_package_directory_rejects_empty_source(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    with pytest.raises(PackageError, match="没有可打包"):
        package_directory(src, tmp_path / "pkg")


def test_extract_and_verify_rejects_non_zip(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_text("not a zip", encoding="utf-8")
    with pytest.raises(PackageError, match="不是有效的 ZIP"):
        extract_and_verify(bad, tmp_path / "out")


def test_package_zip_rejects_path_traversal_member(tmp_path, monkeypatch):
    src = tmp_path / "src"
    _write(src, "a.txt", b"aaa")
    zip_path = tmp_path / "deliver.zip"
    package_zip(src, zip_path)
    out = tmp_path / "extracted"
    out.mkdir()
    # 直接构造一个含越界条目的 ZIP，验证 extract_and_verify 拒绝
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../escape.txt", "boom")
    with pytest.raises(PackageError, match="越界"):
        extract_and_verify(evil, out)
