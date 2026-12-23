"""交付与验收命令行：生成/冻结测试矩阵、独立验收、RTM、导出与干净目录复验。

用法示例（``uv run python -m se_agent.delivery <子命令> --help``）::

    build-matrix --spec spec.json --cases cases.json --approved-by D --output matrix.json
    freeze --spec spec.json --matrix matrix.json --tests-dir tests --approved-by D --out pkg
    accept --target delivery/ --package pkg --out reports/acceptance
    rtm --package pkg --plan plan.json --acceptance reports/acceptance/acceptance.json --out-dir reports
    export --target delivery/ --output delivery.zip
    verify --zip delivery.zip --package pkg --acceptance reports/acceptance/acceptance.json --out reports/verify
    report --package pkg --acceptance reports/acceptance/acceptance.json \
      --rtm reports/rtm.json --verification reports/verify/verification.json --out reports/report.html
    ledger --receipt approved-plan.json --plan --acceptance reports/acceptance/acceptance.json \
      --verification reports/verify/verification.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .acceptance import run_acceptance
from .change_package import create_package, load_package, reapprove_package
from .common import safe_relative, sha256_file, write_json
from .ledger import (
    ACCEPTANCE_NODE,
    REVERIFY_NODE,
    acceptance_check_args,
    load_report,
    record_checks,
    verification_check_args,
)
from .report import collect_report, write_report_html
from .rtm import build_rtm, render_rtm_markdown
from .spec import read_spec
from .test_matrix import build_test_matrix, generate_cases, load_test_matrix
from .verify import export_package, verify_package


def _load_json(path: str | Path, label: str) -> Any:
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"找不到{label}：{source}")
    try:
        return json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"{label}不是有效 JSON：{exc}") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="se-agent-delivery", description="SE_agent 交付与独立验收命令行"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    matrix = sub.add_parser("build-matrix", help="从规格与用例生成测试矩阵")
    matrix.add_argument("--spec", required=True, help="设计规格 JSON（原生或契约 0.1）")
    matrix.add_argument("--cases", help="用例 JSON（对象数组，或 {\"cases\": [...]}）")
    matrix.add_argument("--runtime", help="自动生成用例的运行配置 JSON（start_command/base_url 等）")
    matrix.add_argument("--approved-by", required=True, help="审批/签署测试矩阵的人")
    matrix.add_argument("--output", required=True, help="输出测试矩阵 JSON")
    matrix.add_argument("--notes", default="", help="给 test.md 的补充说明")
    matrix.add_argument("--freeze-file", action="append", default=[], help="需冻结的交付目录测试文件")
    matrix.add_argument("--target", help="交付目录（配合 --freeze-file 计算哈希）")

    freeze = sub.add_parser("freeze", help="冻结规格、测试矩阵与独立验收测试为变更包")
    freeze.add_argument("--spec", required=True)
    freeze.add_argument("--matrix", required=True)
    freeze.add_argument("--tests-dir", help="独立验收测试目录（内容复制到包内 tests/）")
    freeze.add_argument("--approved-by", required=True)
    freeze.add_argument("--out", required=True)
    freeze.add_argument("--notes", default="")

    reapprove = sub.add_parser("reapprove", help="测试变更后重新审批并生成新变更包")
    reapprove.add_argument("--package", required=True)
    reapprove.add_argument("--matrix", required=True)
    reapprove.add_argument("--approved-by", required=True)
    reapprove.add_argument("--reason", required=True)
    reapprove.add_argument("--out", required=True)

    accept = sub.add_parser("accept", help="按冻结测试矩阵执行独立验收")
    accept.add_argument("--target", required=True, help="交付目录（须含 manifest.json）")
    accept.add_argument("--package", required=True, help="冻结变更包目录")
    accept.add_argument("--out", required=True, help="验收报告输出目录")

    rtm = sub.add_parser("rtm", help="生成需求追踪矩阵（RTM）")
    rtm.add_argument("--package", required=True, help="冻结变更包目录")
    rtm.add_argument("--plan", required=True, help="任务计划 JSON")
    rtm.add_argument("--acceptance", help="验收报告 acceptance.json")
    rtm.add_argument("--out-dir", required=True, help="输出 rtm.json 与 rtm.md 的目录")

    export = sub.add_parser("export", help="校验交付清单并打成交付 zip 包")
    export.add_argument("--target", required=True)
    export.add_argument("--output", required=True)

    verify = sub.add_parser("verify", help="干净临时目录解压并离线复验交付包")
    verify.add_argument("--zip", required=True, help="交付 zip 包")
    verify.add_argument("--package", required=True, help="冻结变更包目录")
    verify.add_argument("--acceptance", help="原始验收记录 acceptance.json（用于一致性比对）")
    verify.add_argument("--out", help="复验报告输出目录")

    report = sub.add_parser("report", help="汇总冻结包、验收、RTM 与复验为 HTML 证据报告")
    report.add_argument("--package", required=True, help="冻结变更包目录")
    report.add_argument("--acceptance", help="acceptance.json（可选）")
    report.add_argument("--rtm", help="rtm.json（可选）")
    report.add_argument("--verification", help="verification.json（可选）")
    report.add_argument("--out", required=True, help="输出 HTML 报告路径")
    report.add_argument("--json", help="同时输出机器可读的 JSON 报告")

    ledger = sub.add_parser("ledger", help="把独立验收/复验结论登记到统一运行台账（需台账接口已合入）")
    ledger.add_argument("--receipt", required=True, help="审批凭据 JSON 或批准版计划 JSON")
    ledger.add_argument("--plan", action="store_true", help="--receipt 是计划，从中提取 ledger_receipt")
    ledger.add_argument("--acceptance", help="acceptance.json（可选）")
    ledger.add_argument("--verification", help="verification.json（可选）")
    ledger.add_argument("--run-id", help="运行编号（默认取凭据中的 run_id）")
    return parser


def _cmd_build_matrix(args: argparse.Namespace) -> int:
    spec = read_spec(args.spec)
    if args.cases and args.runtime:
        raise ValueError("--cases 与 --runtime 只能选一个")
    if args.cases:
        payload = _load_json(args.cases, "用例文件")
        cases = payload["cases"] if isinstance(payload, dict) else payload
    else:
        runtime = _load_json(args.runtime, "运行配置") if args.runtime else None
        cases = generate_cases(spec, runtime)
    frozen: dict[str, str] = {}
    if args.freeze_file:
        if not args.target:
            raise ValueError("使用 --freeze-file 时必须提供 --target 交付目录")
        target = Path(args.target)
        for path in args.freeze_file:
            safe_relative(path)
            candidate = target / path
            if not candidate.is_file():
                raise ValueError(f"冻结文件不存在：{candidate}")
            frozen[path] = sha256_file(candidate)
    matrix = build_test_matrix(
        spec, cases, approved_by=args.approved_by, frozen_files=frozen, notes=args.notes,
    )
    write_json(Path(args.output), matrix)
    print(f"测试矩阵已生成：{args.output}（{len(matrix['cases'])} 个用例，{matrix['matrix_hash']}）")
    return 0


def _cmd_freeze(args: argparse.Namespace) -> int:
    spec = read_spec(args.spec)
    matrix = load_test_matrix(args.matrix, spec)
    manifest = create_package(
        args.out, spec=spec, matrix=matrix, approved_by=args.approved_by,
        tests_dir=args.tests_dir, notes=args.notes,
    )
    print(f"变更包已冻结：{args.out}（{manifest['package_hash']}，{len(manifest['files'])} 个文件）")
    return 0


def _cmd_reapprove(args: argparse.Namespace) -> int:
    existing = load_package(args.package)
    matrix = load_test_matrix(args.matrix, existing["spec"])
    manifest = reapprove_package(
        args.package, matrix, args.out, approver=args.approved_by, reason=args.reason,
    )
    print(f"变更包已重新审批：{args.out}（{manifest['package_hash']}）")
    return 0


def _cmd_accept(args: argparse.Namespace) -> int:
    report = run_acceptance(args.target, args.package, output_dir=args.out)
    summary = report["summary"]
    print(
        f"验收结论：{report['status']}（通过 {summary['passed']}/{summary['total']}，"
        f"失败 {summary['failed']}，未执行 {summary['not_run']}）"
    )
    for case in report["cases"]:
        if case["status"] != "passed":
            print(f"  {case['id']} {case['status']}：{case['reason']}")
    print(f"验收报告：{Path(args.out) / 'acceptance.json'}")
    return 0 if report["complete"] else 1


def _cmd_rtm(args: argparse.Namespace) -> int:
    package = load_package(args.package)
    plan = _load_json(args.plan, "任务计划")
    acceptance = _load_json(args.acceptance, "验收记录") if args.acceptance else None
    report = build_rtm(package["spec"], plan, package["matrix"], acceptance)
    out_dir = Path(args.out_dir)
    write_json(out_dir / "rtm.json", report)
    (out_dir / "rtm.md").write_text(render_rtm_markdown(report), encoding="utf-8")
    summary = report["summary"]
    print(
        f"RTM：{'完整' if report['complete'] else '存在缺口'}（已验收 {summary['verified']}/"
        f"{summary['total']}，P0 {summary['p0_verified']}/{summary['p0_total']}）"
    )
    for gap in report["gaps"]:
        print(f"  缺口：{gap}")
    print(f"输出：{out_dir / 'rtm.json'}、{out_dir / 'rtm.md'}")
    return 0 if report["complete"] else 1


def _cmd_export(args: argparse.Namespace) -> int:
    result = export_package(args.target, args.output)
    print(f"交付包已导出：{result['zip_path']}（{result['files']} 个文件，{result['zip_hash']}）")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_package(
        args.zip, args.package, recorded_acceptance=args.acceptance, output_dir=args.out,
    )
    print(f"复验结论：{'通过' if report['ok'] else '失败'}")
    for error in report["errors"]:
        print(f"  问题：{error}")
    for item in report["manifest"]["differences"][:20]:
        print(f"  差异：{item['kind']} {item['path']}")
    if report["acceptance"] is not None:
        summary = report["acceptance"]["summary"]
        print(
            f"  复验验收：{summary['passed']}/{summary['total']} 通过，"
            f"失败 {summary['failed']}，未执行 {summary['not_run']}"
        )
    if args.out:
        print(f"复验报告：{Path(args.out) / 'verification.json'}")
    return 0 if report["ok"] else 1


def _cmd_report(args: argparse.Namespace) -> int:
    report = collect_report(
        args.package, acceptance=args.acceptance, rtm=args.rtm,
        verification=args.verification,
    )
    write_report_html(report, args.out)
    if args.json:
        write_json(Path(args.json), report)
    print(f"证据报告：{args.out}（{'证据链完整' if report['overall_ok'] else '证据链不完整'}）")
    for check in report["checks"]:
        print(f"  {check['label']}：{check['detail']}")
    return 0


def _cmd_ledger(args: argparse.Namespace) -> int:
    if not args.acceptance and not args.verification:
        raise ValueError("至少提供 --acceptance 或 --verification 之一")
    checks: list[tuple[str, dict[str, Any]]] = []
    if args.acceptance:
        report = load_report(args.acceptance, "验收记录")
        checks.append((
            ACCEPTANCE_NODE, acceptance_check_args(report, report_path=args.acceptance),
        ))
    if args.verification:
        report = load_report(args.verification, "复验记录")
        checks.append((
            REVERIFY_NODE, verification_check_args(report, report_path=args.verification),
        ))
    nodes = record_checks(args.receipt, checks, run_id=args.run_id, from_plan=args.plan)
    print("已登记台账检查：" + "、".join(nodes))
    for node, kwargs in checks:
        print(f"  {node}：{'通过' if kwargs['passed'] else '未通过'}，"
              f"清单 {kwargs['manifest_hash']}，证据 {kwargs['evidence']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    handlers = {
        "build-matrix": _cmd_build_matrix,
        "freeze": _cmd_freeze,
        "reapprove": _cmd_reapprove,
        "accept": _cmd_accept,
        "rtm": _cmd_rtm,
        "export": _cmd_export,
        "verify": _cmd_verify,
        "report": _cmd_report,
        "ledger": _cmd_ledger,
    }
    try:
        return handlers[args.command](args)
    except (ValueError, OSError) as exc:
        print(f"交付验收错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
