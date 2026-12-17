"""交付层：整体交付物清单、独立验收、RTM 与干净目录复验。

模块分工：
- ``manifest``：对交付目录逐文件计算 SHA-256，生成根哈希并写出 ``manifest.json``，
  供独立验收与干净目录复验比对（T2.3）。
"""

from .manifest import ManifestError, build_manifest, verify_manifest

__all__ = [
    "ManifestError",
    "build_manifest",
    "verify_manifest",
]
