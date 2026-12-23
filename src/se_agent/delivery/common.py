"""交付层公共工具：稳定哈希、相对路径校验与 JSON 写入。

哈希统一使用 ``sha256:<hex>`` 前缀（与 ``delivery.manifest`` 及编排层一致）。
路径只接受相对 POSIX 路径，拒绝绝对路径、盘符、反斜杠与 ``..``。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Any


def canonical(value: Any) -> str:
    """返回稳定的规范化 JSON 文本，用于内容哈希。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(value: Any) -> str:
    """对 JSON 可序列化对象计算规范哈希，返回 ``sha256:<hex>``。"""
    return "sha256:" + hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    """返回带前缀的字节摘要。"""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """返回带前缀的文件摘要。"""
    return sha256_bytes(path.read_bytes())


def safe_relative(path: Any, *, label: str = "路径", error: type[Exception] = ValueError) -> str:
    """校验并返回规范相对 POSIX 路径；非法输入抛出指定异常。"""
    if not isinstance(path, str) or not path.strip():
        raise error(f"{label}无效：{path!r}")
    if "\\" in path or ":" in path:
        raise error(f"{label}含非法分隔符：{path!r}")
    relative = PurePosixPath(path)
    if relative.is_absolute() or ".." in relative.parts or relative.as_posix() != path:
        raise error(f"{label}不是规范相对路径：{path!r}")
    return path


def write_json(path: Path, data: Any) -> None:
    """UTF-8 写出带缩进的 JSON（末尾换行）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
