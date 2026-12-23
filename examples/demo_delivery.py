"""离线演示 D 线交付验收闭环：冻结测试 → 独立验收 → RTM → 导出 → 干净目录复验 → 篡改拦截。

示例使用全组基准规格 ``examples/specs/campus-study-design.json``。演示会临时生成一个
参考实现（仅用于验证交付层，不代表 C 的最终代码）与 D 的独立验收测试，全程不调用模型、
不访问外网。

运行::

    uv run python examples/demo_delivery.py
    uv run python examples/demo_delivery.py --out data/delivery-demo
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from se_agent.delivery.acceptance import run_acceptance  # noqa: E402
from se_agent.delivery.change_package import create_package  # noqa: E402
from se_agent.delivery.common import write_json  # noqa: E402
from se_agent.delivery.manifest import build_manifest  # noqa: E402
from se_agent.delivery.rtm import build_rtm, render_rtm_markdown  # noqa: E402
from se_agent.delivery.spec import read_spec  # noqa: E402
from se_agent.delivery.test_matrix import build_test_matrix  # noqa: E402
from se_agent.delivery.verify import export_package, verify_package  # noqa: E402

SPACES_SOURCE = '''"""数据层：只读模拟自习空间数据与筛选函数（演示用参考实现）。"""

FIELDS = ("id", "name", "building", "hours", "source", "updated_at")
PERIODS = ("全天", "上午", "下午", "晚间")
DATA = [
    {"id": "SP-001", "name": "静学楼 A101 自习室", "building": "静学楼",
     "hours": ["上午", "下午"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-002", "name": "静学楼 A203 阅览室", "building": "静学楼",
     "hours": ["全天"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-003", "name": "明德楼 B102 自习室", "building": "明德楼",
     "hours": ["下午", "晚间"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-004", "name": "明德楼 B305 讨论室", "building": "明德楼",
     "hours": ["上午", "下午"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-005", "name": "博学楼 C201 自习室", "building": "博学楼",
     "hours": ["全天"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-006", "name": "博学楼 C108 阅览室", "building": "博学楼",
     "hours": ["晚间"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-007", "name": "静学楼 A305 讨论室", "building": "静学楼",
     "hours": ["晚间"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
    {"id": "SP-008", "name": "明德楼 B201 阅览室", "building": "明德楼",
     "hours": ["上午"], "source": "教务处模拟数据", "updated_at": "2026-12-15 08:00"},
]


def list_spaces() -> list[dict]:
    return [dict(item) for item in DATA]


def filter_spaces(building: str = "", period: str = "", keyword: str = "") -> list[dict]:
    result = []
    for item in DATA:
        if building and building != "全部" and item["building"] != building:
            continue
        if period and period != "全部" and period not in item["hours"]:
            continue
        if keyword and keyword.lower() not in item["name"].lower():
            continue
        result.append(dict(item))
    return result
'''

RENDER_SOURCE = '''"""前端渲染（演示用参考实现）：把空间列表渲染为单页 HTML。"""

from html import escape

import spaces

STYLE = "body{font-family:sans-serif;margin:24px}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 8px}"


def render_page(items: list[dict]) -> str:
    rows = []
    for item in items:
        cells = "".join(
            f"<td>{escape(str(item[field]))}</td>"
            for field in ("id", "name", "building", "source", "updated_at")
        )
        rows.append(f"<tr>{cells}</tr>")
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<style>{STYLE}</style></head><body><h1>校园自习空间查询</h1>"
        "<table><thead><tr><th>编号</th><th>名称</th><th>楼宇</th>"
        "<th>来源</th><th>更新时间</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        "<p>数据来源：教务处模拟数据；更新时间：2026-12-15 08:00</p></body></html>"
    )


def render_index() -> str:
    return render_page(spaces.list_spaces())
'''

SERVER_SOURCE = '''"""服务层（演示用参考实现）：标准库 http.server 暴露只读空间数据接口。"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

import render
import spaces


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/spaces":
            self._send(200, json.dumps(spaces.list_spaces(), ensure_ascii=False), "application/json; charset=utf-8")
        elif self.path == "/":
            self._send(200, render.render_index(), "text/html; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def _send(self, status, text, content_type):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
'''

ACCEPTANCE_TEST_SOURCE = '''"""D 独立验收测试：只依赖规格验收条件，不复用构建方测试或实现细节。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import render  # noqa: E402
import spaces  # noqa: E402


def test_r001_list_fields_complete():
    rows = spaces.list_spaces()
    assert rows, "列表不能为空"
    for row in rows:
        for field in spaces.FIELDS:
            value = row.get(field)
            assert value not in (None, "", []), f"{row.get('id')} 的 {field} 为空"
    html = render.render_index()
    for row in rows:
        for field in ("id", "name", "building", "source", "updated_at"):
            assert row[field] in html, f"页面缺少 {row[field]}"


def test_r002_building_filter():
    buildings = sorted({row["building"] for row in spaces.DATA})
    assert len(buildings) >= 3, "至少 3 栋楼"
    target = buildings[0]
    filtered = spaces.filter_spaces(building=target)
    assert filtered and all(row["building"] == target for row in filtered)
    assert len(filtered) < len(spaces.DATA)
    assert len(spaces.filter_spaces(building="全部")) == len(spaces.DATA)
    assert len(spaces.filter_spaces(building="")) == len(spaces.DATA)


def test_r003_period_filter():
    filtered = spaces.filter_spaces(period="上午")
    assert filtered and all("上午" in row["hours"] or "全天" in row["hours"] for row in filtered)
    evening = spaces.filter_spaces(period="晚间")
    assert evening != filtered
    assert len(spaces.filter_spaces(period="")) == len(spaces.DATA)


def test_r005_source_and_updated_visible():
    html = render.render_index()
    assert "来源" in html and "更新时间" in html
    for row in spaces.DATA:
        assert row["source"] in html and row["updated_at"] in html


def test_r006_keyword_case_insensitive():
    upper = spaces.filter_spaces(keyword="A")
    lower = spaces.filter_spaces(keyword="a")
    assert upper and upper == lower
    assert all("a" in row["name"].lower() for row in upper)
    assert len(upper) < len(spaces.DATA)
'''


def _cases() -> list[dict]:
    python = sys.executable

    def pytest_case(case_id: str, requirement: str, title: str, test_name: str) -> dict:
        return {
            "id": case_id, "requirement_ids": [requirement], "title": title, "kind": "command",
            "command": [python, "-m", "pytest", f"tests/acceptance/test_campus_study.py::{test_name}", "-q"],
        }

    return [
        pytest_case("TC-001", "R-001", "列表五个字段完整且非空", "test_r001_list_fields_complete"),
        pytest_case("TC-002", "R-002", "按楼宇筛选并可恢复全部", "test_r002_building_filter"),
        pytest_case("TC-003", "R-003", "按开放时段筛选", "test_r003_period_filter"),
        {
            "id": "TC-004", "requirement_ids": ["R-004"], "title": "GET /api/spaces 返回非空 JSON 数组",
            "kind": "http", "start_command": [python, "server.py", "{port}"],
            "url": "http://127.0.0.1:{port}/api/spaces", "expect_status": 200,
            "expect_json": "array_non_empty",
            "required_fields": ["id", "name", "building", "hours", "source", "updated_at"],
        },
        pytest_case("TC-005", "R-005", "来源与更新时间可见", "test_r005_source_and_updated_visible"),
        pytest_case("TC-006", "R-006", "关键词模糊匹配忽略大小写", "test_r006_keyword_case_insensitive"),
    ]


def _plan(requirement_ids: list[str]) -> dict:
    return {
        "plan_id": "PLAN-CAMPUS-DEMO",
        "requirement_ids": requirement_ids,
        "tasks": [
            {"id": "T-001", "name": "数据层", "type": "code", "requirements": ["R-004"],
             "depends_on": [], "outputs": ["spaces.py"], "acceptance": ["数据字段完整"]},
            {"id": "T-002", "name": "服务层", "type": "code", "requirements": ["R-004", "R-005"],
             "depends_on": ["T-001"], "outputs": ["server.py"], "acceptance": ["接口返回 200 JSON 数组"]},
            {"id": "T-003", "name": "前端展示与筛选", "type": "code",
             "requirements": ["R-001", "R-002", "R-003", "R-005", "R-006"],
             "depends_on": ["T-001"], "outputs": ["render.py"], "acceptance": ["筛选与展示可用"]},
        ],
    }


def _build_target(target: Path) -> dict:
    target.mkdir(parents=True)
    (target / "spaces.py").write_text(SPACES_SOURCE, encoding="utf-8")
    (target / "render.py").write_text(RENDER_SOURCE, encoding="utf-8")
    (target / "server.py").write_text(SERVER_SOURCE, encoding="utf-8")
    return build_manifest(target, produced_by="demo-reference-implementation")


def _tamper_zip(source: Path, destination: Path) -> None:
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(destination, "w") as changed:
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename == "spaces.py":
                data = data.replace(b'"\xe5\x85\xa8\xe5\xa4\xa9"', b'"\xe5\x85\xa8\xe5\xa4\xa9\xe4\xb8\x8d\xe5\x87\x86"', 1)
            changed.writestr(info, data)


def main() -> int:
    parser = argparse.ArgumentParser(description="交付验收闭环离线演示")
    parser.add_argument("--out", help="输出目录（默认使用临时目录）")
    args = parser.parse_args()
    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="se-agent-delivery-demo-"))
    if out.exists():
        if any(out.iterdir()):
            print(f"输出目录非空，请换一个目录：{out}", file=sys.stderr)
            return 2
    else:
        out.mkdir(parents=True)
    spec_path = ROOT / "examples" / "specs" / "campus-study-design.json"
    spec = read_spec(spec_path)
    requirement_ids = [row["id"] for row in spec["requirements"]]

    target = out / "target"
    manifest = _build_target(target)
    print(f"[1] 参考交付目录与清单：{target}（{len(manifest['files'])} 个文件，{manifest['root_hash']}）")

    cases = _cases()
    matrix = build_test_matrix(spec, cases, approved_by="D", notes="校园自习空间查询独立验收矩阵")
    write_json(out / "test_matrix.json", matrix)
    tests_root = out / "d-tests"
    (tests_root / "acceptance").mkdir(parents=True)
    (tests_root / "acceptance" / "test_campus_study.py").write_text(
        ACCEPTANCE_TEST_SOURCE, encoding="utf-8"
    )
    package = out / "change_package"
    frozen = create_package(
        package, spec=spec, matrix=matrix, approved_by="D", tests_dir=tests_root,
    )
    print(f"[2] 测试矩阵与冻结变更包：{matrix['matrix_hash']} / {frozen['package_hash']}")

    report_dir = out / "acceptance-report"
    acceptance = run_acceptance(target, package, output_dir=report_dir)
    summary = acceptance["summary"]
    print(
        f"[3] 独立验收：{acceptance['status']}（通过 {summary['passed']}/{summary['total']}，"
        f"失败 {summary['failed']}，未执行 {summary['not_run']}）"
    )
    for case in acceptance["cases"]:
        print(f"    {case['id']} {case['status']}  {case['title']}")

    plan = _plan(requirement_ids)
    write_json(out / "plan.json", plan)
    rtm = build_rtm(spec, plan, matrix, acceptance)
    write_json(out / "rtm.json", rtm)
    (out / "rtm.md").write_text(render_rtm_markdown(rtm), encoding="utf-8")
    rtm_summary = rtm["summary"]
    print(
        f"[4] RTM：{'完整' if rtm['complete'] else '存在缺口'}（已验收 {rtm_summary['verified']}/"
        f"{rtm_summary['total']}，P0 {rtm_summary['p0_verified']}/{rtm_summary['p0_total']}）"
    )

    zip_path = out / "delivery.zip"
    exported = export_package(target, zip_path)
    verify_dir = out / "verify-report"
    verification = verify_package(
        zip_path, package,
        recorded_acceptance=report_dir / "acceptance.json", output_dir=verify_dir,
    )
    print(f"[5] 导出与干净目录复验：{'通过' if verification['ok'] else '失败'}"
          f"（root_hash={exported['root_hash']}）")
    for error in verification["errors"]:
        print(f"    问题：{error}")

    tampered_zip = out / "tampered.zip"
    _tamper_zip(zip_path, tampered_zip)
    tampered = verify_package(tampered_zip, package, recorded_acceptance=report_dir / "acceptance.json")
    print(f"[6] 篡改演示：复验结论 {'通过' if tampered['ok'] else '失败（符合预期）'}")
    for item in tampered["manifest"]["differences"]:
        print(f"    差异：{item['kind']} {item['path']}")

    expected_ok = (
        acceptance["complete"]
        and rtm["complete"]
        and verification["ok"]
        and not tampered["ok"]
        and manifest["root_hash"] == exported["root_hash"]
    )
    print(f"演示产出目录：{out}")
    if not expected_ok:
        print("演示预期未全部满足，请检查输出。", file=sys.stderr)
        return 1
    print("演示完成：验收通过 → RTM 完整 → 干净复验通过 → 篡改被拦截。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
