"""把 D 线独立验收 / 干净复验结论登记到 B 线统一运行台账（可选桥接层）。

对应 B 线 ``docs/14-run-ledger.md`` 的下游接口::

    flow.record_check(receipt, "acceptance.http", passed=...,
                      manifest_hash=..., evidence=...)

依赖方向保持不变：``delivery`` 核心模块不导入 ``orchestration``。本模块只在
``record_*`` 被显式调用、且未注入 ``flow`` 时惰性导入 ``Workflow``；台账接口
尚未合入的环境会抛出明确错误，**绝不静默跳过登记**（静默跳过会让台账看起来
完整却没有下游证据）。

登记前校验证据报告的类型、版本与哈希字段，避免把「模型说通过」或过期证据写进台账。
"""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path
from typing import Any

ACCEPTANCE_NODE = "acceptance.delivery"
REVERIFY_NODE = "acceptance.reverify"
HASH_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")


class LedgerError(ValueError):
    """台账证据不合格或台账接口未就绪。"""


def _hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HASH_PATTERN.fullmatch(value):
        raise LedgerError(f"{label}不是有效的 sha256 哈希：{value!r}")
    return value


def _require_type(report: Any, artifact: str, version_field: str, version: str) -> dict[str, Any]:
    if not isinstance(report, dict):
        raise LedgerError("证据报告必须是对象")
    if report.get("artifact_type") != artifact:
        raise LedgerError(f"证据 artifact_type 不正确（应为 {artifact}）")
    if report.get(version_field) != version:
        raise LedgerError(f"证据 {version_field} 不是 {version}（不同判定口径不可登记）")
    return report


def _reference(prefix: str, report: dict[str, Any], report_path: str | Path | None) -> str:
    """生成跨机器稳定的证据引用；显式给出报告路径时附上路径便于人工追溯。"""
    digest = _hash(report.get("matrix_hash"), "matrix_hash")
    location = str(Path(report_path).resolve()) if report_path is not None else ""
    return f"{prefix}#{digest}" + (f"@{location}" if location else "")


def acceptance_check_args(
    acceptance: dict[str, Any], *, report_path: str | Path | None = None
) -> dict[str, Any]:
    """把独立验收报告映射为 ``Workflow.record_check`` 的关键字参数（纯函数）。"""
    report = _require_type(acceptance, "delivery_acceptance", "acceptance_version", "0.1")
    if type(report.get("complete")) is not bool or not isinstance(report.get("status"), str):
        raise LedgerError("验收报告缺少 complete / status 结论字段")
    return {
        "passed": report["complete"] is True and report["status"] == "passed",
        "manifest_hash": _hash(report.get("target_manifest_root_hash"), "验收清单根哈希"),
        "evidence": _reference("acceptance.json", report, report_path),
    }


def verification_check_args(
    verification: dict[str, Any], *, report_path: str | Path | None = None
) -> dict[str, Any]:
    """把干净目录复验报告映射为 ``Workflow.record_check`` 的关键字参数（纯函数）。"""
    report = _require_type(verification, "delivery_verification", "verify_version", "0.1")
    if type(report.get("ok")) is not bool:
        raise LedgerError("复验报告缺少 ok 结论字段")
    manifest = report.get("manifest")
    if not isinstance(manifest, dict):
        raise LedgerError("复验报告缺少清单核对结果")
    return {
        "passed": report["ok"] is True,
        "manifest_hash": _hash(manifest.get("root_hash"), "复验清单根哈希"),
        "evidence": _reference("verification.json", report, report_path),
    }


def load_report(value: str | Path | dict[str, Any], label: str) -> dict[str, Any]:
    """读取证据 JSON；已是字典时原样返回。"""
    if isinstance(value, dict):
        return value
    path = Path(value)
    if not path.is_file():
        raise LedgerError(f"找不到{label}：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise LedgerError(f"{label}不是有效 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise LedgerError(f"{label}根节点必须是对象")
    return data


def load_receipt(value: str | Path | dict[str, Any], *, from_plan: bool = False) -> dict[str, Any]:
    """读取 B 线审批凭据；``from_plan`` 时从批准版计划中提取 ``ledger_receipt``。"""
    if isinstance(value, dict):
        receipt = value
    else:
        path = Path(value)
        if not path.is_file():
            raise LedgerError(f"找不到审批凭据或计划文件：{path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise LedgerError(f"审批凭据不是有效 JSON：{exc}") from exc
        receipt = payload.get("ledger_receipt") if from_plan else payload
        if not isinstance(receipt, dict):
            raise LedgerError("批准版计划缺少 ledger_receipt")
    missing = {"run_id", "generation", "approval_hash"} - set(receipt)
    if missing:
        raise LedgerError(f"审批凭据缺少字段：{', '.join(sorted(missing))}")
    return receipt


def _load_workflow() -> Any:
    """惰性导入 B 线 Workflow；未合入台账接口时给明确错误。"""
    try:
        module = importlib.import_module("se_agent.orchestration.workflow")
    except ImportError as exc:
        raise LedgerError(f"无法加载统一运行台账模块：{exc}") from exc
    workflow = getattr(module, "Workflow", None)
    if workflow is None or not hasattr(workflow, "record_check"):
        raise LedgerError(
            "当前分支尚无 Workflow.record_check；待 B 线统一运行台账合入 main 后才能登记"
        )
    return workflow


def _resolve_flow(receipt: dict[str, Any], flow: Any, run_id: str | None) -> Any:
    if flow is not None:
        if not hasattr(flow, "record_check"):
            raise LedgerError("注入的 flow 没有 record_check 方法")
        return flow
    rid = run_id or receipt.get("run_id")
    if not isinstance(rid, str) or not rid.strip():
        raise LedgerError("缺少运行编号（run_id）")
    return _load_workflow()(rid)


def record_checks(
    receipt: str | Path | dict[str, Any],
    checks: list[tuple[str, dict[str, Any]]],
    *,
    flow: Any = None,
    run_id: str | None = None,
    from_plan: bool = False,
) -> list[str]:
    """把若干 ``(node, kwargs)`` 登记到台账，返回已登记节点名列表。

    ``checks`` 的 ``kwargs`` 由 ``acceptance_check_args`` /
    ``verification_check_args`` 生成；本函数不自行判定通过与否。
    """
    if not checks:
        raise LedgerError("没有可登记的检查结果")
    payload = load_receipt(receipt, from_plan=from_plan)
    target = _resolve_flow(payload, flow, run_id)
    recorded: list[str] = []
    for node, kwargs in checks:
        if not isinstance(node, str) or not node.strip():
            raise LedgerError("检查节点名不能为空")
        if set(kwargs) != {"passed", "manifest_hash", "evidence"}:
            raise LedgerError(f"{node} 的检查参数不符合台账接口")
        target.record_check(payload, node, **kwargs)
        recorded.append(node)
    return recorded
