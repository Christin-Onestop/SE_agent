"""交付层：交付物清单、代码生成、导出包、独立验收、RTM、测试冻结与干净目录复验。

模块分工：
- ``manifest``：对交付目录逐文件计算 SHA-256，生成根哈希并写出 ``manifest.json``，
  供独立验收与干净目录复验比对（T2.3）。
- ``coder``：工具循环编码（读代码 → 补丁 → 跑测试 → 校验），模型函数可注入（T5.1）。
- ``package``：导出包与干净目录复验骨架（T3.1），用清单固化交付物、支持 ZIP 打包
  与解压复验；``PackageError`` 专指该模块的导出包错误。
- ``spec`` / ``common``：规格规范化视图与公共哈希/路径工具。
- ``test_matrix``：冻结测试矩阵（用例、冻结文件、matrix_hash）与 test.md（FR-25/27）。
- ``change_package``：规格 + 测试矩阵 + 验收测试的冻结变更包与重新审批（FR-27），
  其异常为 ``ChangePackageError``，与 ``package.PackageError`` 区分。
- ``acceptance``：隔离副本中的独立验收执行（命令 / HTTP / 人工项）（FR-25）。
- ``rtm``：需求 → 任务 → 测试 → 证据矩阵与覆盖缺口（FR-26）。
- ``verify``：确定性 zip、干净目录复验、篡改差异与结论比对（FR-28/29，T3.2/T3.3）。
- ``report``：交付证据报告（T4.1 降级实现），把冻结包/验收/RTM/复验汇成自包含 HTML。
- ``ledger``：B 线统一运行台账的**可选桥接层**（T3.4 联动），只在显式调用时惰性导入
  ``Workflow``，不改变 ``delivery`` 核心不依赖 ``orchestration`` 的方向。
- ``cli``：``python -m se_agent.delivery`` 命令行入口。
"""

from .acceptance import AcceptanceError, judge_command_output, resolve_argv, run_acceptance
from .change_package import (
    ChangePackageError,
    create_package,
    load_package,
    reapprove_package,
)
from .coder import CoderError, apply_patch, run_test, tool_loop
from .manifest import ManifestError, build_manifest, verify_manifest
from .package import (
    PackageError,
    extract_and_verify,
    package_directory,
    package_zip,
)
from .report import ReportError, collect_report, render_evidence_html, write_report_html
from .rtm import RTMError, build_rtm, render_rtm_markdown
from .spec import SpecError, load_spec, normalize_spec, read_spec, render_spec_markdown
from .test_matrix import (
    TestMatrixError,
    build_test_matrix,
    generate_cases,
    load_test_matrix,
    matrix_hash,
    render_test_markdown,
    validate_test_matrix,
)
from .verify import VerificationError, export_package, verify_package

__all__ = [
    "AcceptanceError",
    "ChangePackageError",
    "CoderError",
    "ManifestError",
    "PackageError",
    "RTMError",
    "ReportError",
    "SpecError",
    "TestMatrixError",
    "VerificationError",
    "apply_patch",
    "build_manifest",
    "build_rtm",
    "build_test_matrix",
    "collect_report",
    "create_package",
    "export_package",
    "extract_and_verify",
    "generate_cases",
    "judge_command_output",
    "load_package",
    "load_spec",
    "load_test_matrix",
    "matrix_hash",
    "normalize_spec",
    "package_directory",
    "package_zip",
    "read_spec",
    "reapprove_package",
    "render_evidence_html",
    "render_rtm_markdown",
    "render_spec_markdown",
    "render_test_markdown",
    "resolve_argv",
    "run_acceptance",
    "run_test",
    "tool_loop",
    "validate_test_matrix",
    "verify_manifest",
    "verify_package",
    "write_report_html",
]
