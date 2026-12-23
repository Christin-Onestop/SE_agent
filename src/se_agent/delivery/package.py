"""交付层：导出包与干净目录复验骨架（T3.1）。

把已验收的交付目录打包为可离线复验的导出包，核心是用交付层自己的
``manifest``（逐文件 SHA-256 + 根哈希）固化交付物，供下游独立复验（T3.2）与
篡改拦截（T3.3）比对。

与编排层 ``orchestration.handoff`` 的职责区分：

- ``handoff`` 的交接包目标 ``homework3``，记录**任务执行过程**（spec/plan/execution/
  artifacts 与人工验收记录），是"过程交接"。
- 本模块的导出包固化**最终交付物本身**（已组装的代码产物 + 交付物清单），是"产物
  固化"，供干净目录冷启复验使用。两者不重复。

约定（与 ``manifest.py`` 完全一致）：

- 哈希统一 ``sha256:<hex>`` 前缀；清单路径仅相对 POSIX 路径。
- 纯规则函数不读环境、不写文件、不发请求，便于离线单测。
- fail-closed：校验失败、路径越界一律报错，不静默接受。
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .manifest import MANIFEST_FILENAME, build_manifest, verify_manifest

PACKAGE_VERSION = "0.1"
PACKAGE_META_FILENAME = "package.json"


class PackageError(ValueError):
    """导出包不满足约定。"""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PackageError(message)


def _safe_relative(path: str) -> PurePosixPath:
    """校验相对 POSIX 路径，越界或格式非法即报错。"""
    _require(isinstance(path, str) and bool(path.strip()), f"路径无效：{path!r}")
    _require("\\" not in path and ":" not in path, f"路径含非法分隔符：{path!r}")
    relative = PurePosixPath(path)
    _require(not relative.is_absolute() and ".." not in relative.parts,
             f"路径越界：{path!r}")
    _require(relative.as_posix() == path, f"路径需为规范相对路径：{path!r}")
    return relative


def _copy_deliverables(src: Path, dst: Path) -> None:
    """把交付目录逐文件复制到目标目录，排除既有清单（将重新生成）。"""
    if not src.is_dir():
        raise PackageError(f"交付目录不存在：{src}")
    src_resolved = src.resolve()
    dst.mkdir(parents=True, exist_ok=True)
    copied = 0
    for entry in sorted(src.rglob("*")):
        if not entry.is_file():
            continue
        resolved = entry.resolve()
        if not resolved.is_relative_to(src_resolved):
            continue
        relative = resolved.relative_to(src_resolved).as_posix()
        if relative in {MANIFEST_FILENAME, PACKAGE_META_FILENAME}:
            continue
        target = (dst / relative).resolve()
        if not target.is_relative_to(dst.resolve()):
            raise PackageError(f"产物路径越界：{relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resolved, target)
        copied += 1
    _require(copied > 0, f"交付目录没有可打包的文件：{src}")


def _write_package_meta(dst: Path, *, source: str) -> None:
    """写出 package.json（导出包元信息）。

    先于 manifest.json 写出，使清单把 package.json 也纳入哈希；因此这里**不记录
    root_hash**（否则与清单形成循环依赖），root_hash 由 manifest.json 权威给出。
    """
    meta: dict[str, Any] = {
        "package_version": PACKAGE_VERSION,
        "artifact_type": "delivery_package",
        "source": source,
        "manifest_file": MANIFEST_FILENAME,
    }
    (dst / PACKAGE_META_FILENAME).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def package_directory(src: str | Path, out: str | Path, *, produced_by: str = "delivery") -> Path:
    """把交付目录打包为目录形式导出包，返回导出包目录。

    导出包内容：交付文件 + ``package.json``（元信息）+ ``manifest.json``（交付物清单）。
    清单由 ``build_manifest`` 生成，涵盖 package.json 在内的全部文件，是后续复验的
    比对基准（root_hash 以清单为准）。
    """
    src_path, out_path = Path(src), Path(out)
    _copy_deliverables(src_path, out_path)
    _write_package_meta(out_path, source=str(src_path.resolve()))
    build_manifest(out_path, produced_by=produced_by)
    return out_path


def package_zip(src: str | Path, out_zip: str | Path, *, produced_by: str = "delivery") -> Path:
    """把交付目录打包为 ZIP，返回 ZIP 文件路径。

    先打包为目录导出包（含清单），再压缩；ZIP 内不保留绝对路径。
    """
    src_path, zip_path = Path(src), Path(out_zip)
    package = package_directory(src_path, zip_path.with_suffix("") / "_package_tmp",
                                produced_by=produced_by)
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for entry in sorted(package.rglob("*")):
                if entry.is_file():
                    arcname = entry.relative_to(package).as_posix()
                    _safe_relative(arcname)
                    zf.write(entry, arcname)
    finally:
        shutil.rmtree(package, ignore_errors=True)
    return zip_path


def extract_and_verify(zip_path: str | Path, extract_dir: str | Path) -> dict[str, Any]:
    """解压导出包到干净目录并复验清单，返回清单对象。

    这是干净目录冷启复验（T3.2）的骨架：解压后调用 ``verify_manifest`` 复核逐文件
    哈希与根哈希，任何不一致（篡改、增删、改清单）都报错。
    """
    zip_path, extract_dir = Path(zip_path), Path(extract_dir)
    _require(zip_path.is_file(), f"导出包不存在：{zip_path}")
    if not zipfile.is_zipfile(zip_path):
        raise PackageError(f"不是有效的 ZIP 导出包：{zip_path}")
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            _safe_relative(member.filename)
            target = (extract_dir / member.filename).resolve()
            if not target.is_relative_to(extract_dir.resolve()):
                raise PackageError(f"ZIP 内路径越界：{member.filename}")
        zf.extractall(extract_dir)
    return verify_manifest(extract_dir)
