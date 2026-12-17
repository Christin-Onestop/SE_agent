from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from se_agent.delivery.manifest import (
    MANIFEST_FILENAME,
    ManifestError,
    build_manifest,
    compute_files,
    root_hash,
    verify_manifest,
)


def _write(root: Path, relative: str, content: bytes) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def test_compute_files_hashes_every_file_and_skips_manifest(tmp_path):
    _write(tmp_path, "index.html", b"<html></html>")
    _write(tmp_path, "src/app.py", b"print('hi')\n")
    (tmp_path / MANIFEST_FILENAME).write_text("{}", encoding="utf-8")
    files = compute_files(tmp_path)
    assert set(files) == {"index.html", "src/app.py"}
    assert files["index.html"] == "sha256:" + hashlib.sha256(b"<html></html>").hexdigest()
    assert files["src/app.py"] == "sha256:" + hashlib.sha256(b"print('hi')\n").hexdigest()


def test_compute_files_rejects_empty_directory(tmp_path):
    with pytest.raises(ManifestError, match="为空"):
        compute_files(tmp_path)


def test_root_hash_is_stable_and_order_independent():
    files = {"b.txt": "sha256:bb", "a.txt": "sha256:aa"}
    first = root_hash(files)
    assert first.startswith("sha256:")
    assert root_hash({"a.txt": "sha256:aa", "b.txt": "sha256:bb"}) == first


def test_root_hash_rejects_bad_digest():
    with pytest.raises(ManifestError, match="格式错误"):
        root_hash({"a.txt": "not-a-hash"})


def test_build_and_verify_round_trip(tmp_path):
    _write(tmp_path, "index.html", b"<html></html>")
    _write(tmp_path, "src/app.py", b"print(1)\n")
    manifest = build_manifest(tmp_path)
    assert manifest["root_hash"].startswith("sha256:")
    assert verify_manifest(tmp_path) == manifest


def test_build_manifest_is_deterministic(tmp_path):
    _write(tmp_path, "a.txt", b"x")
    _write(tmp_path, "b.txt", b"y")
    first = build_manifest(tmp_path)
    second = build_manifest(tmp_path)
    assert first == second


def test_verify_detects_modified_file(tmp_path):
    _write(tmp_path, "app.py", b"print(1)\n")
    build_manifest(tmp_path)
    _write(tmp_path, "app.py", b"print(2)\n")
    with pytest.raises(ManifestError, match="哈希校验失败"):
        verify_manifest(tmp_path)


def test_verify_detects_added_file(tmp_path):
    _write(tmp_path, "app.py", b"print(1)\n")
    build_manifest(tmp_path)
    _write(tmp_path, "extra.py", b"print(2)\n")
    with pytest.raises(ManifestError, match="文件集合与清单不一致"):
        verify_manifest(tmp_path)


def test_verify_detects_deleted_file(tmp_path):
    _write(tmp_path, "app.py", b"print(1)\n")
    _write(tmp_path, "note.txt", b"hi")
    build_manifest(tmp_path)
    (tmp_path / "note.txt").unlink()
    with pytest.raises(ManifestError, match="文件集合与清单不一致"):
        verify_manifest(tmp_path)


def test_verify_detects_tampered_manifest(tmp_path):
    _write(tmp_path, "app.py", b"print(1)\n")
    manifest = build_manifest(tmp_path)
    manifest["files"]["app.py"] = "sha256:" + "0" * 64
    (tmp_path / MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ManifestError):
        verify_manifest(tmp_path)


def test_verify_requires_manifest(tmp_path):
    _write(tmp_path, "app.py", b"print(1)\n")
    with pytest.raises(ManifestError, match="缺少交付物清单"):
        verify_manifest(tmp_path)
