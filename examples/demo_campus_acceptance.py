"""D 线独立验收端到端演示：以全组基准样例规格与 C 线参考实现为靶子。

与 ``examples/demo_delivery.py``（自建最小示例、验证交付层本身）不同，本脚本直接使用
仓库内两条真实基线：

- 规格：``examples/specs/campus-study-design.json``（全组端到端开发基准，只读）；
- 交付物：``examples/deliverables/campus-study/``（C 线参考实现，含 ``manifest.json``）。

D 独立出题（``tests/acceptance/test_r00*.py`` 从规格验收条件推导，不复用 C 的自测），
跑完整条证据链：冻结测试矩阵 → 变更包 → 独立验收 → RTM → 导出 zip → 干净目录复验 →
「改代码并重建清单」的篡改反例。全程离线：不调用模型、不读密钥、不访问外网。

运行::

    uv run python examples/demo_campus_acceptance.py
    uv run python examples/demo_campus_acceptance.py --out data/campus-acceptance
    uv run python examples/demo_campus_acceptance.py --json
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from se_agent.delivery.acceptance import run_acceptance  # noqa: E402
from se_agent.delivery.change_package import create_package  # noqa: E402
from se_agent.delivery.common import write_json  # noqa: E402
from se_agent.delivery.ledger import (  # noqa: E402
    ACCEPTANCE_NODE,
    REVERIFY_NODE,
    acceptance_check_args,
    verification_check_args,
)
from se_agent.delivery.manifest import build_manifest, verify_manifest  # noqa: E402
from se_agent.delivery.report import collect_report, write_report_html  # noqa: E402
from se_agent.delivery.rtm import build_rtm, render_rtm_markdown  # noqa: E402
from se_agent.delivery.spec import read_spec  # noqa: E402
from se_agent.delivery.test_matrix import build_test_matrix  # noqa: E402
from se_agent.delivery.verify import export_package, verify_package  # noqa: E402

SPEC_PATH = ROOT / "examples" / "specs" / "campus-study-design.json"
TARGET_PATH = ROOT / "examples" / "deliverables" / "campus-study"

# 演示用任务计划：把 6 条需求映射到 3 个模块任务，供 RTM 校验「需求→任务」覆盖。
# 真实场景中由 B 线编排层产出（T2.1）；这里只作为离线演示输入。
PLAN: dict[str, Any] = {
    "project": "campus-study",
    "tasks": [
        {"id": "T-001", "title": "MOD-01 数据层", "requirements": ["R-004"]},
        {"id": "T-002", "title": "MOD-02 服务层", "requirements": ["R-004", "R-005"]},
        {
            "id": "T-003",
            "title": "MOD-03 前端",
            "requirements": ["R-001", "R-002", "R-003", "R-005", "R-006"],
        },
    ],
}

# D 独立编写的验收测试：从规格的 6 条验收条件推导，放在冻结变更包的 tests/ 中，
# 验收时叠加到交付目录副本（与 C 的 tests/test_campus_study_reference.py 不同源）。
_HEAD = '''"""D 独立验收用例（冻结变更包内），只读交付产物，不复用构建方自测。"""

import unittest
from pathlib import Path

import data

ROOT = Path(__file__).resolve().parents[2]


def read_text(relative):
    return (ROOT / relative).read_text(encoding="utf-8")

'''

ACCEPTANCE_TESTS: dict[str, str] = {
    "test_r001.py": _HEAD + '''
class R001(unittest.TestCase):
    def test_rows_have_five_visible_fields(self):
        rows = data.list_spaces()
        self.assertGreaterEqual(len(rows), 8)
        for row in rows:
            for field in ("id", "name", "building", "source", "updated_at"):
                self.assertIn(field, row)
                self.assertTrue(str(row[field]).strip(), f"{row['id']} 的 {field} 为空")

    def test_page_declares_five_columns_and_renders_rows(self):
        html = read_text("static/index.html")
        for label in ("编号", "名称", "楼宇", "来源", "更新时间"):
            self.assertIn(label, html)
        js = read_text("static/app.js")
        self.assertIn('"id", "name", "building", "hours", "source", "updated_at"', js)
        self.assertIn("spaces-body", html)
''',
    "test_r002.py": _HEAD + '''
class R002(unittest.TestCase):
    def test_building_filter_contract(self):
        html = read_text("static/index.html")
        js = read_text("static/app.js")
        self.assertIn('id="building-filter"', html)
        self.assertIn("全部", html)
        self.assertIn("state.building", js)
        self.assertIn("item.building !== state.building", js)
        self.assertIn("populateFilters", js)

    def test_each_building_has_matching_rows_and_all_restores(self):
        rows = data.list_spaces()
        buildings = data.list_buildings()
        self.assertGreaterEqual(len(buildings), 3)
        for building in buildings:
            selected = [row for row in rows if row["building"] == building]
            self.assertTrue(selected, f"{building} 没有可展示的空间")
            self.assertTrue(all(row["building"] == building for row in selected))
        self.assertEqual(len(rows), len(data.list_spaces()))
''',
    "test_r003.py": _HEAD + '''
class R003(unittest.TestCase):
    def test_hours_filter_contract(self):
        html = read_text("static/index.html")
        js = read_text("static/app.js")
        self.assertIn('id="hours-filter"', html)
        self.assertIn("hoursContain", js)
        self.assertIn("全天", js)
        for period in ("全天", "上午", "下午", "晚间"):
            self.assertIn(period, js)

    def test_full_day_covers_every_period(self):
        rows = data.list_spaces()
        for period in ("全天", "上午", "下午", "晚间"):
            selected = [
                row for row in rows
                if row["hours"] == "全天" or row["hours"] == period
            ]
            self.assertTrue(selected, f"{period} 没有可展示的空间")
            self.assertTrue(all(row["hours"] in ("全天", period) for row in selected))
''',
    "test_r005.py": _HEAD + '''
class R005(unittest.TestCase):
    def test_source_and_updated_at_are_non_empty(self):
        self.assertTrue(data.SOURCE.strip())
        self.assertTrue(data.UPDATED_AT.strip())
        for row in data.list_spaces():
            self.assertTrue(str(row["source"]).strip())
            self.assertTrue(str(row["updated_at"]).strip())

    def test_page_shows_source_and_updated_at(self):
        html = read_text("static/index.html")
        js = read_text("static/app.js")
        self.assertIn('id="source"', html)
        self.assertIn('id="updated-at"', html)
        self.assertIn("el.source.textContent", js)
        self.assertIn("el.updatedAt.textContent", js)
''',
    "test_r006.py": _HEAD + '''
class R006(unittest.TestCase):
    def test_keyword_filter_contract(self):
        html = read_text("static/index.html")
        js = read_text("static/app.js")
        self.assertIn('id="keyword"', html)
        self.assertIn("state.keyword", js)
        self.assertIn("toLowerCase()", js)
        self.assertIn(".includes(kw)", js)

    def test_keyword_is_case_insensitive_substring(self):
        rows = data.list_spaces()
        for keyword in ("b", "图书馆"):
            needle = keyword.lower()
            selected = [row for row in rows if needle in row["name"].lower()]
            self.assertTrue(selected, f"关键词 {keyword!r} 没有匹配项")
            self.assertTrue(all(needle in row["name"].lower() for row in selected))
''',
}

_START_SERVER = "import server; server.make_server('127.0.0.1', {port}).serve_forever()"


def build_cases() -> list[dict[str, Any]]:
    """按 6 条验收条件出题：5 个独立 unittest 命令用例 + 1 个真实 HTTP 用例。"""
    cases: list[dict[str, Any]] = []
    command_map = [
        ("R-001", "列表条目五字段齐全", "test_r001.py"),
        ("R-002", "楼宇筛选契约与数据", "test_r002.py"),
        ("R-003", "时段筛选与全天覆盖", "test_r003.py"),
    ]
    for req_id, title, filename in command_map:
        cases.append(
            {
                "id": f"TC-{len(cases) + 1:03d}",
                "requirement_ids": [req_id],
                "title": title,
                "kind": "command",
                "command": [
                    "{python}", "-m", "unittest", "discover",
                    "-s", "tests/acceptance", "-p", filename, "-v",
                ],
                "timeout_seconds": 60,
            }
        )
    cases.append(
        {
            "id": f"TC-{len(cases) + 1:03d}",
            "requirement_ids": ["R-004"],
            "title": "GET /api/spaces 返回非空只读数据",
            "kind": "http",
            "start_command": ["{python}", "-c", _START_SERVER],
            "url": "http://127.0.0.1:{port}/api/spaces",
            "expect_status": 200,
            "expect_json": "array_non_empty",
            "required_fields": ["id", "name", "building", "hours", "source", "updated_at"],
            "startup_timeout_seconds": 20,
        }
    )
    for req_id, title, filename in (
        ("R-005", "来源与更新时间可见", "test_r005.py"),
        ("R-006", "关键词忽略大小写模糊匹配", "test_r006.py"),
    ):
        cases.append(
            {
                "id": f"TC-{len(cases) + 1:03d}",
                "requirement_ids": [req_id],
                "title": title,
                "kind": "command",
                "command": [
                    "{python}", "-m", "unittest", "discover",
                    "-s", "tests/acceptance", "-p", filename, "-v",
                ],
                "timeout_seconds": 60,
            }
        )
    return cases


def _write_acceptance_tests(root: Path) -> None:
    target = root / "acceptance"
    target.mkdir(parents=True, exist_ok=True)
    for name, source in ACCEPTANCE_TESTS.items():
        (target / name).write_text(source, encoding="utf-8")


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(f"演示未达到预期：{message}")


def run(out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    spec = read_spec(SPEC_PATH)
    verify_manifest(TARGET_PATH)

    tests_root = out / "d-tests"
    _write_acceptance_tests(tests_root)
    matrix = build_test_matrix(spec, build_cases(), approved_by="D")
    write_json(out / "test_matrix.json", matrix)
    write_json(out / "plan.json", PLAN)
    package = out / "change_package"
    manifest = create_package(
        package, spec=spec, matrix=matrix, approved_by="D",
        tests_dir=tests_root, notes="基准样例 campus-study 的 D 独立验收冻结包",
    )

    acceptance = run_acceptance(TARGET_PATH, package, output_dir=out / "acceptance")
    _check(acceptance["complete"], "独立验收应 6/6 通过")
    rtm = build_rtm(spec, PLAN, matrix, acceptance)
    _check(rtm["complete"], "RTM 应无覆盖缺口")
    write_json(out / "rtm.json", rtm)
    (out / "rtm.md").write_text(render_rtm_markdown(rtm), encoding="utf-8")

    exported = export_package(TARGET_PATH, out / "delivery.zip")
    verification = verify_package(
        out / "delivery.zip", package,
        recorded_acceptance=out / "acceptance" / "acceptance.json",
        output_dir=out / "verify",
    )
    _check(verification["ok"], "干净目录复验应通过")
    _check(verification["recorded_acceptance"]["match"] is True, "复验结论应与原验收一致")

    # 篡改反例：改交付代码后重建清单（掩盖文件哈希变化），仍应被独立验收与记录比对抓到。
    tamper = out / "tamper"
    tamper_target = tamper / "target"
    shutil.copytree(TARGET_PATH, tamper_target)
    source = tamper_target / "data.py"
    text = source.read_text(encoding="utf-8")
    replaced = text.replace('SOURCE = "模拟数据（教学原型）"', 'SOURCE = ""')
    _check(replaced != text, "篡改反例应确实改到 data.py")
    source.write_text(replaced, encoding="utf-8")
    build_manifest(tamper_target)
    export_package(tamper_target, tamper / "tampered.zip")
    tampered = verify_package(
        tamper / "tampered.zip", package,
        recorded_acceptance=out / "acceptance" / "acceptance.json",
        output_dir=tamper / "verify",
    )
    _check(not tampered["ok"], "改代码并重建清单后复验必须失败")
    _check(bool(tampered["errors"]), "复验失败须给出具体原因")

    # T4.1 降级实现：把全部证据汇总成自包含 HTML 报告（离线可看，不加载外部资源）。
    report = collect_report(
        package,
        acceptance=out / "acceptance" / "acceptance.json",
        rtm=out / "rtm.json",
        verification=out / "verify" / "verification.json",
    )
    _check(report["overall_ok"], "报告应判定证据链完整")
    write_report_html(report, out / "report.html")

    # 下游台账对接产物：只生成 B 线 Workflow.record_check 需要的检查参数，不伪造审批凭据。
    # 真实登记由 B 线批准版计划中的 ledger_receipt 驱动（见 docs/14-delivery.md）。
    ledger_checks = [
        {
            "node": ACCEPTANCE_NODE,
            **acceptance_check_args(
                acceptance, report_path=out / "acceptance" / "acceptance.json"
            ),
        },
        {
            "node": REVERIFY_NODE,
            **verification_check_args(
                verification, report_path=out / "verify" / "verification.json"
            ),
        },
    ]
    _check(all(item["passed"] for item in ledger_checks), "台账检查参数应如实记为通过")
    write_json(out / "ledger_checks.json", {
        "note": "检查参数；登记需 B 线批准版计划的 ledger_receipt，演示不伪造凭据",
        "checks": ledger_checks,
    })

    summary = {
        "ok": True,
        "spec": str(SPEC_PATH.relative_to(ROOT)),
        "target": str(TARGET_PATH.relative_to(ROOT)),
        "spec_hash": matrix["spec_ref"]["spec_hash"],
        "matrix_hash": matrix["matrix_hash"],
        "package_hash": manifest["package_hash"],
        "manifest_root_hash": exported["root_hash"],
        "zip_hash": exported["zip_hash"],
        "acceptance": acceptance["summary"],
        "rtm": rtm["summary"],
        "reverified": verification["acceptance"]["summary"],
        "tamper_blocked": {
            "ok": False,
            "errors": tampered["errors"],
            "recorded_match": tampered["recorded_acceptance"]["match"],
            "failed_cases": [
                case["id"] for case in (tampered["acceptance"] or {}).get("cases", [])
                if case["status"] != "passed"
            ],
        },
        "report": str(out / "report.html"),
        "ledger_checks": [item["node"] for item in ledger_checks],
        "out": str(out),
    }
    write_json(out / "run_record.json", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="基准样例 D 线独立验收端到端演示（离线）")
    parser.add_argument("--out", help="产物目录；不给则用临时目录")
    parser.add_argument("--json", action="store_true", help="以单行 JSON 输出运行记录")
    args = parser.parse_args(argv)
    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="se-agent-campus-"))
    try:
        summary = run(out)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"演示失败：{exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print("D 独立验收闭环（campus-study 基准样例，离线）")
        print(f"  规格/矩阵/包哈希：{summary['spec_hash'][:18]}… / "
              f"{summary['matrix_hash'][:18]}… / {summary['package_hash'][:18]}…")
        print(f"  独立验收：{summary['acceptance']['passed']}/{summary['acceptance']['total']} 通过")
        print(f"  RTM：{summary['rtm']['verified']}/{summary['rtm']['total']} 已验证，"
              f"P0 {summary['rtm']['p0_verified']}/{summary['rtm']['p0_total']}")
        print(f"  干净目录复验：通过（{summary['reverified']['passed']}/"
              f"{summary['reverified']['total']} 重跑通过）")
        print(f"  篡改反例：被拦截，失败用例 {summary['tamper_blocked']['failed_cases']}")
        print(f"  台账检查参数：{', '.join(summary['ledger_checks'])}（登记需 B 线审批凭据）")
        print(f"  产物：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
