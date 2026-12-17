"""交付物清单：对交付目录逐文件计算 SHA-256，生成根哈希并写出 ``manifest.json``。

这是交付层唯一不依赖上游计划的任务（T2.3）。下游独立验收（T2.4）与干净目录复验
（T3.2/T3.3）以本模块产出的清单为比对基准：任何文件的增、删、改都会导致根哈希变化。

约定（与 ``orchestration/contracts.py`` 保持一致）：
- 哈希字符串统一使用 ``sha256:<hex>`` 前缀；文件哈希与根哈希均如此。
- 清单内路径只使用相对 POSIX 路径（``/`` 分隔），不接受绝对路径、``..``、反斜杠或盘符。
- 文件按路径排序、清单自身被排除，保证同一目录多次生成的清单确定一致。
- 纯规则函数不读环境、不写文件、不发请求，便于离线单测。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Any

MANIFEST_VERSION = "0.1"
MANIFEST_FILENAME = "manifest.json"


class ManifestError(ValueError):
    """交付物清单不满足约定。"""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestError(message)


def sha256_hex(data: bytes) -> str:
    """返回带 ``sha256:`` 前缀的十六进制摘要，与全项目哈希约定一致。"""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _safe_relative(path: str) -> PurePosixPath:
    """把清单内路径规范化为安全的相对 POSIX 路径，越界或格式非法即报错。"""
    _require(isinstance(path, str) and bool(path.strip()), f"产物路径无效：{path!r}")
    _require("\\" not in path and ":" not in path, f"产物路径含非法分隔符：{path!r}")
    relative = PurePosixPath(path)
    _require(not relative.is_absolute() and ".." not in relative.parts,
             f"产物路径越界：{path!r}")
    _require(relative.as_posix() == path, f"产物路径需为规范相对路径：{path!r}")
    return relative


def compute_files(root: Path) -> dict[str, str]:
    """遍历目录返回 ``{相对路径: sha256:<hex>}``，按路径排序、排除清单自身。

    空目录报错，避免把"没有交付物"伪装成"已交付"。
    """
    if not root.is_dir():
        raise ManifestError(f"交付目录不存在：{root}")
    root_resolved = root.resolve()
    hashes: dict[str, str] = {}
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        resolved = entry.resolve()
        if not resolved.is_relative_to(root_resolved):
            continue
        relative = resolved.relative_to(root_resolved).as_posix()
        if relative == MANIFEST_FILENAME:
            continue
        hashes[relative] = sha256_hex(resolved.read_bytes())
    _require(bool(hashes), f"交付目录为空，没有可清点的文件：{root}")
    return hashes


def root_hash(files: dict[str, str]) -> str:
    """由 ``{路径: 文件哈希}`` 计算清单根哈希，保证清单内容可复核。"""
    _require(isinstance(files, dict) and bool(files), "文件清单不能为空")
    normalized: dict[str, str] = {}
    for path, digest in files.items():
        _safe_relative(path)
        _require(isinstance(digest, str) and digest.startswith("sha256:"),
                 f"{path} 的文件哈希格式错误：{digest!r}")
        normalized[path] = digest
    canonical = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_hex(canonical.encode("utf-8"))


def build_manifest(root: Path, *, produced_by: str = "delivery") -> dict[str, Any]:
    """生成交付物清单并写出 ``manifest.json``，返回该清单对象。

    清单包含逐文件 SHA-256 与根哈希；根哈希由除 ``root_hash`` 外的字段规范化后计算。
    """
    files = compute_files(root)
    body: dict[str, Any] = {
        "manifest_version": MANIFEST_VERSION,
        "artifact_type": "delivery_manifest",
        "produced_by": produced_by,
        "files": files,
    }
    body["root_hash"] = root_hash(files)
    target = root / MANIFEST_FILENAME
    target.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return body


def verify_manifest(root: Path) -> dict[str, Any]:
    """读取并校验 ``manifest.json``，返回清单对象。

    校验：清单结构、逐文件哈希可复算、根哈希一致、无多余或缺失文件。任何不一致都报错，
    因此篡改（改文件、增删文件、改清单）都会被拒绝。
    """
    manifest_path = root / MANIFEST_FILENAME
    _require(manifest_path.is_file(), f"缺少交付物清单：{manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ManifestError(f"交付物清单无效：{exc}") from exc
    _require(isinstance(manifest, dict), "交付物清单根节点必须是对象")
    _require(manifest.get("manifest_version") == MANIFEST_VERSION,
             f"manifest_version 必须为 {MANIFEST_VERSION}")
    _require(manifest.get("artifact_type") == "delivery_manifest",
             "artifact_type 必须为 delivery_manifest")
    files = manifest.get("files")
    _require(isinstance(files, dict) and bool(files), "清单缺少非空 files")
    recorded_root = manifest.get("root_hash")
    _require(isinstance(recorded_root, str) and recorded_root.startswith("sha256:"),
             "清单缺少合法的 root_hash")
    if root_hash(files) != recorded_root:
        raise ManifestError("根哈希不匹配：清单可能被篡改")
    current = compute_files(root)
    if set(current) != set(files):
        missing = sorted(set(files) - set(current))
        extra = sorted(set(current) - set(files))
        raise ManifestError(f"文件集合与清单不一致，缺失 {missing}，额外 {extra}")
    for path, digest in files.items():
        _require(isinstance(digest, str) and digest.startswith("sha256:"),
                 f"{path} 的文件哈希格式错误：{digest!r}")
        if current.get(path) != digest:
            raise ManifestError(f"文件哈希校验失败：{path}")
    return manifest
