"""交付证据报告：把冻结包、独立验收、RTM 与复验结论汇总为可离线查看的 HTML。

这是 T4.1「交付与验收页面」的降级实现（命令行 + 自包含 HTML/Markdown/JSON 报告），
不引入前端框架或额外依赖。原则与交付层一致：

- 只读产物，不改冻结包、验收记录或交付目录；
- 未提供的证据显示「未提供」，绝不写成「通过」；
- 所有动态文本做 HTML 转义，报告内不加载外部资源、不执行脚本。
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .change_package import load_package

REPORT_VERSION = "0.1"
ARTIFACT_TYPE = "delivery_evidence_report"

# 证据必须来自对应产物，且绑定同一个冻结变更包；只比 matrix_hash 会在
# 「重新审批但矩阵内容恰好不变」时放过旧的验收/复验记录。
EVIDENCE_ARTIFACTS = {
    "验收记录": "delivery_acceptance",
    "RTM 记录": "delivery_rtm",
    "复验记录": "delivery_verification",
}
EVIDENCE_PACKAGE_FIELDS = {
    "验收记录": "package_hash",
    "复验记录": "change_package_hash",
}

STATUS_LABELS = {
    "ok": "通过",
    "failed": "未通过",
    "pending": "未完成",
    "not_provided": "未提供",
}
CASE_LABELS = {"passed": "通过", "failed": "未通过", "not_run": "未执行"}
RTM_LABELS = {
    "verified": "已验证",
    "failed": "未通过",
    "not_run": "待验收",
    "missing_task": "缺任务",
    "missing_test": "缺测试",
}


class ReportError(ValueError):
    """报告输入不合法或与冻结矩阵不一致。"""


def _load_json(value: Any, label: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    path = Path(value)
    if not path.is_file():
        raise ReportError(f"找不到{label}：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ReportError(f"{label}不是有效 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ReportError(f"{label}根节点必须是对象")
    return data


def collect_report(
    package_dir: str | Path,
    *,
    acceptance: str | Path | dict[str, Any] | None = None,
    rtm: str | Path | dict[str, Any] | None = None,
    verification: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """读取冻结包与三类可选证据，返回可序列化、可渲染的报告对象。

    提供的证据必须与冻结矩阵 ``matrix_hash`` 一致、类型正确且绑定同一个冻结变更包，
    否则直接报错（不展示过期证据）。
    """
    package = load_package(package_dir)
    matrix = package["matrix"]
    matrix_hash = matrix["matrix_hash"]
    acceptance_report = _load_json(acceptance, "验收记录")
    rtm_report = _load_json(rtm, "RTM 记录")
    verification_report = _load_json(verification, "复验记录")
    for label, report in (
        ("验收记录", acceptance_report), ("RTM 记录", rtm_report), ("复验记录", verification_report),
    ):
        if report is None:
            continue
        if report.get("matrix_hash") != matrix_hash:
            raise ReportError(f"{label}与当前冻结测试矩阵哈希不一致，须重新生成证据")
        if report.get("artifact_type") != EVIDENCE_ARTIFACTS[label]:
            raise ReportError(
                f"{label}的 artifact_type 不正确（应为 {EVIDENCE_ARTIFACTS[label]}）"
            )
        field = EVIDENCE_PACKAGE_FIELDS.get(label)
        if field is not None and report.get(field) != package["package_hash"]:
            raise ReportError(
                f"{label}绑定的冻结变更包与当前不一致（{field}），须重新审批并重跑验收与复验"
            )

    acceptance_ok = acceptance_report is not None and acceptance_report.get("complete") is True
    rtm_ok = rtm_report is not None and rtm_report.get("complete") is True
    verification_ok = verification_report is not None and verification_report.get("ok") is True
    overall_ok = acceptance_ok and rtm_ok and verification_ok

    def check(label: str, status: str, detail: str) -> dict[str, str]:
        return {"label": label, "status": status, "detail": detail}

    checks = [
        check("冻结变更包", "ok", f"package_hash={package['package_hash']}"),
        check(
            "独立验收",
            "not_provided" if acceptance_report is None else ("ok" if acceptance_ok else "failed"),
            "未提供 acceptance.json" if acceptance_report is None
            else f"{acceptance_report.get('status', '未知')}，"
                 f"{acceptance_report.get('summary', {}).get('passed', 0)}/"
                 f"{acceptance_report.get('summary', {}).get('total', 0)} 通过",
        ),
        check(
            "RTM 覆盖",
            "not_provided" if rtm_report is None else ("ok" if rtm_ok else "failed"),
            "未提供 rtm.json" if rtm_report is None
            else f"{rtm_report.get('summary', {}).get('verified', 0)}/"
                 f"{rtm_report.get('summary', {}).get('total', 0)} 已验证",
        ),
        check(
            "干净目录复验",
            "not_provided" if verification_report is None else ("ok" if verification_ok else "failed"),
            "未提供 verification.json" if verification_report is None
            else ("复验通过" if verification_ok else "复验失败"),
        ),
    ]
    return {
        "report_version": REPORT_VERSION,
        "artifact_type": ARTIFACT_TYPE,
        "spec_ref": dict(matrix["spec_ref"]),
        "spec_id": package["normalized_spec"]["spec_id"],
        "title": package["normalized_spec"]["title"],
        "matrix_hash": matrix_hash,
        "package_hash": package["package_hash"],
        "approved_by": package["manifest"].get("approved_by", ""),
        "case_count": len(matrix["cases"]),
        "matrix_cases": matrix["cases"],
        "frozen_files": matrix.get("frozen_files", {}),
        "overall_ok": overall_ok,
        "checks": checks,
        "acceptance": acceptance_report,
        "rtm": rtm_report,
        "verification": verification_report,
    }


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _badge(status: str, labels: dict[str, str] | None = None) -> str:
    labels = labels or STATUS_LABELS
    return f'<span class="badge {_esc(status)}">{_esc(labels.get(status, status))}</span>'


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{_esc(item)}</th>" for item in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


_STYLE = """
:root { color-scheme: light; }
body { margin: 0; padding: 32px; background: #f6f7f9; color: #1f2329;
       font: 14px/1.6 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; }
main { max-width: 1080px; margin: 0 auto; }
h1 { font-size: 24px; margin: 0 0 8px; }
h2 { font-size: 18px; margin: 28px 0 12px; }
p.note { color: #5f6672; margin: 4px 0 16px; }
section { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px;
          padding: 18px 20px; margin-bottom: 16px; }
code { background: #f1f3f5; padding: 1px 5px; border-radius: 4px; font-size: 12px;
       word-break: break-all; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { border-bottom: 1px solid #eceef1; text-align: left; padding: 8px 10px;
         vertical-align: top; }
th { background: #fafbfc; font-weight: 600; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px;
         font-weight: 600; }
.ok, .passed, .verified { background: #e6f4ea; color: #137333; }
.failed, .not_run, .pending, .missing_task, .missing_test { background: #fce8e6; color: #c5221f; }
.not_provided { background: #fef7e0; color: #8a6100; }
.cards { display: flex; flex-wrap: wrap; gap: 12px; }
.card { flex: 1 1 220px; border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; }
.card .label { color: #5f6672; font-size: 12px; }
.card .value { margin-top: 6px; font-size: 15px; font-weight: 600; word-break: break-all; }
.empty { color: #8a6100; }
ul { margin: 6px 0; padding-left: 20px; }
footer { color: #8a9099; font-size: 12px; margin-top: 24px; }
"""


def render_evidence_html(report: dict[str, Any]) -> str:
    """把报告对象渲染成自包含 HTML（无外部资源、无脚本、动态文本已转义）。"""
    parts = [
        "<!DOCTYPE html>", '<html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>交付证据报告 · {_esc(report['spec_id'])}</title>",
        f"<style>{_STYLE}</style></head><body><main>",
        f"<h1>交付证据报告 · {_esc(report['title'])}</h1>",
        f'<p class="note">规格 <code>{_esc(report["spec_id"])}</code> · '
        f'规格哈希 <code>{_esc(report["spec_ref"]["spec_hash"])}</code> · '
        f'矩阵哈希 <code>{_esc(report["matrix_hash"])}</code> · '
        f'包哈希 <code>{_esc(report["package_hash"])}</code> · '
        f'审批人 {_esc(report["approved_by"])}</p>',
        "<section><h2>结论</h2>",
        _badge("ok" if report["overall_ok"] else "failed",
               {"ok": "证据链完整", "failed": "证据链不完整"}),
        '<div class="cards">',
    ]
    for item in report["checks"]:
        parts.append(
            f'<div class="card"><div class="label">{_esc(item["label"])} '
            f'{_badge(item["status"])}</div><div class="value">{_esc(item["detail"])}</div></div>'
        )
    parts.append("</div></section>")

    parts.append("<section><h2>冻结测试矩阵</h2>")
    parts.append(
        f'<p class="note">共 {_esc(report["case_count"])} 个用例，'
        f'矩阵哈希 <code>{_esc(report["matrix_hash"])}</code>；'
        f'冻结文件 {_esc(len(report["frozen_files"]))} 个。</p>'
    )
    rows = []
    for case in report["matrix_cases"]:
        target = case.get("url") or " ".join(case.get("command", [])) or case.get("instructions", "")
        rows.append([
            _esc(case.get("id", "")),
            _esc("、".join(case.get("requirement_ids", []))),
            _esc(case.get("title", "")),
            _esc(case.get("kind", "")),
            f"<code>{_esc(target)}</code>",
        ])
    parts.append(_table(["用例", "需求", "标题", "类型", "执行内容"], rows))
    if report["frozen_files"]:
        parts.append("<ul>" + "".join(
            f"<li><code>{_esc(path)}</code>：{_esc(digest)}</li>"
            for path, digest in sorted(report["frozen_files"].items())
        ) + "</ul>")
    parts.append("</section>")

    acceptance = report.get("acceptance")
    parts.append("<section><h2>独立验收用例</h2>")
    if acceptance is None:
        parts.append('<p class="empty">未提供验收记录（acceptance.json），不计为通过。</p>')
    else:
        summary = acceptance.get("summary", {})
        parts.append(
            f'<p class="note">结论 {_esc(acceptance.get("status", ""))}：'
            f'{_esc(summary.get("passed", 0))}/{_esc(summary.get("total", 0))} 通过，'
            f'失败 {_esc(summary.get("failed", 0))}，未执行 {_esc(summary.get("not_run", 0))}。'
            f'清单根哈希 <code>{_esc(acceptance.get("target_manifest_root_hash", ""))}</code></p>'
        )
        rows = [
            [
                _esc(case.get("id", "")),
                _esc("、".join(case.get("requirement_ids", []))),
                _esc(case.get("title", "")),
                _esc(case.get("kind", "")),
                _badge(case.get("status", ""), CASE_LABELS),
                _esc(case.get("reason", "")),
            ]
            for case in acceptance.get("cases", [])
        ]
        parts.append(_table(["用例", "需求", "标题", "类型", "状态", "原因"], rows))
    parts.append("</section>")

    rtm = report.get("rtm")
    parts.append("<section><h2>需求追踪矩阵（RTM）</h2>")
    if rtm is None:
        parts.append('<p class="empty">未提供 RTM（rtm.json），不计为通过。</p>')
    else:
        summary = rtm.get("summary", {})
        parts.append(
            f'<p class="note">已验证 {_esc(summary.get("verified", 0))}/'
            f'{_esc(summary.get("total", 0))}，P0 '
            f'{_esc(summary.get("p0_verified", 0))}/{_esc(summary.get("p0_total", 0))}。</p>'
        )
        rows = []
        for row in rtm.get("rows", []):
            evidence = "、".join(
                f"{item['case']}:{CASE_LABELS.get(item['status'], item['status'])}"
                for item in row.get("evidence", [])
            )
            rows.append([
                _esc(row.get("requirement_id", "")),
                _esc(row.get("priority", "")),
                _esc("、".join(row.get("modules", []))),
                _esc("、".join(row.get("tasks", []))),
                _esc("、".join(row.get("tests", []))),
                _badge(row.get("status", ""), RTM_LABELS),
                _esc(evidence),
                _esc("；".join(row.get("gaps", []))),
            ])
        parts.append(_table(
            ["需求", "优先级", "模块", "任务", "测试", "状态", "证据", "缺口"], rows
        ))
        if rtm.get("gaps"):
            parts.append("<ul>" + "".join(f"<li>{_esc(gap)}</li>" for gap in rtm["gaps"]) + "</ul>")
    parts.append("</section>")

    verification = report.get("verification")
    parts.append("<section><h2>干净目录复验与篡改拦截</h2>")
    if verification is None:
        parts.append('<p class="empty">未提供复验记录（verification.json），不计为通过。</p>')
    else:
        parts.append(
            f'<p class="note">结论 {_badge("ok" if verification.get("ok") else "failed")} · '
            f'zip 哈希 <code>{_esc(verification.get("package_zip", {}).get("zip_hash", ""))}</code>'
            f'</p>'
        )
        manifest_report = verification.get("manifest", {})
        parts.append(
            f'<p class="note">清单：{_esc(manifest_report.get("ok"))}，'
            f'根哈希 <code>{_esc(manifest_report.get("root_hash", ""))}</code>，'
            f'{_esc(manifest_report.get("file_count", 0))} 个文件。</p>'
        )
        differences = manifest_report.get("differences", [])
        if differences:
            parts.append("<ul>" + "".join(
                f"<li>{_esc(item.get('kind', ''))} {_esc(item.get('path', ''))}</li>"
                for item in differences
            ) + "</ul>")
        recorded = verification.get("recorded_acceptance", {})
        if recorded.get("provided"):
            parts.append(
                f'<p class="note">与原验收记录比对：'
                f'{_badge("ok" if recorded.get("match") else "failed")}</p>'
            )
        errors = verification.get("errors", [])
        if errors:
            parts.append("<ul>" + "".join(f"<li>{_esc(item)}</li>" for item in errors) + "</ul>")
    parts.append("</section>")

    parts.append(
        "<footer>本页由 <code>python -m se_agent.delivery report</code> 离线生成；"
        "未提供的证据一律显示「未提供」，跳过的检查不会被写成通过。</footer>"
        "</main></body></html>"
    )
    return "\n".join(parts) + "\n"


def write_report_html(report: dict[str, Any], path: str | Path) -> Path:
    """渲染并写出 HTML 报告，返回文件路径。"""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_evidence_html(report), encoding="utf-8")
    return destination
