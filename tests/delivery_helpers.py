"""交付验收层测试共用夹具：最小示例规格、可运行交付目录与冻结变更包。"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from typing import Any

from se_agent.delivery.change_package import create_package
from se_agent.delivery.common import write_json
from se_agent.delivery.manifest import build_manifest
from se_agent.delivery.test_matrix import build_test_matrix

SPEC: dict[str, Any] = {
    "title": "示例待办服务",
    "overview": "只读待办接口与关键词筛选的最小示例，用于交付验收层测试。",
    "requirements": [
        {
            "id": "R-001",
            "priority": "Must",
            "description": "以 HTTP 接口返回待办列表。",
            "acceptance": "GET /api/todos 返回 200 且 JSON 数组非空，每项含 id、title 字段。",
        },
        {
            "id": "R-002",
            "priority": "Must",
            "description": "按关键词筛选待办。",
            "acceptance": "输入关键词后只返回标题包含关键词的条目。",
        },
        {
            "id": "R-003",
            "priority": "Should",
            "description": "异常时显示错误提示。",
            "acceptance": "页面可见包含“错误”的提示文字。",
        },
    ],
    "modules": [
        {"id": "MOD-01", "name": "服务", "responsibility": "提供待办数据", "requirement_ids": ["R-001"]},
        {"id": "MOD-02", "name": "界面", "responsibility": "筛选与提示", "requirement_ids": ["R-002", "R-003"]},
    ],
    "interfaces": [
        {
            "id": "IF-001",
            "name": "待办查询",
            "source_module": "MOD-01",
            "target_module": "MOD-02",
            "contract": "GET /api/todos 返回待办数组",
        }
    ],
    "constraints": ["仅使用模拟数据"],
    "assumptions": ["至少 2 条待办"],
}

APP_SOURCE = '''"""最小待办数据模块（验收层测试夹具）。"""

DATA = [
    {"id": 1, "title": "买牛奶"},
    {"id": 2, "title": "写作业"},
]
ERROR_HINT = "加载失败时显示错误提示"


def todos(keyword: str = "") -> list[dict]:
    if not keyword:
        return list(DATA)
    needle = keyword.lower()
    return [item for item in DATA if needle in item["title"].lower()]
'''

BROKEN_APP_SOURCE = APP_SOURCE.replace(
    '''    needle = keyword.lower()
    return [item for item in DATA if needle in item["title"].lower()]''',
    "    return list(DATA)",
)

SERVER_SOURCE = '''"""只读待办 HTTP 服务（验收层测试夹具）。"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

import app


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/api/todos":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(app.DATA, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
'''

ACCEPTANCE_TEST_SOURCE = '''"""D 独立编写的验收测试（来自冻结变更包，不取构建方目录中的同名文件）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app  # noqa: E402


def test_r002_keyword_filter():
    assert [item["title"] for item in app.todos("牛奶")] == ["买牛奶"]
    assert app.todos("") == app.DATA


def test_r003_error_hint():
    assert "错误" in app.ERROR_HINT
'''

BUILDER_TEST_SOURCE = '''from app import todos


def test_builder_own_filter():
    assert len(todos("牛奶")) == 1
'''


def write_target(root: Path, *, broken: bool = False, with_builder_tests: bool = True) -> Path:
    """写出一个带清单的交付目录（可切换为筛选失效版）。"""
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text(BROKEN_APP_SOURCE if broken else APP_SOURCE, encoding="utf-8")
    (root / "server.py").write_text(SERVER_SOURCE, encoding="utf-8")
    if with_builder_tests:
        tests = root / "tests"
        tests.mkdir(exist_ok=True)
        (tests / "test_builder.py").write_text(BUILDER_TEST_SOURCE, encoding="utf-8")
    build_manifest(root)
    return root


def write_package_tests(tests_root: Path) -> Path:
    target = tests_root / "acceptance"
    target.mkdir(parents=True, exist_ok=True)
    (target / "test_todos.py").write_text(ACCEPTANCE_TEST_SOURCE, encoding="utf-8")
    return tests_root


def default_cases() -> list[dict[str, Any]]:
    return [
        {
            "id": "TC-001",
            "requirement_ids": ["R-001"],
            "title": "接口返回非空待办数组",
            "kind": "http",
            "start_command": [sys.executable, "server.py", "{port}"],
            "url": "http://127.0.0.1:{port}/api/todos",
            "expect_status": 200,
            "expect_json": "array_non_empty",
            "required_fields": ["id", "title"],
        },
        {
            "id": "TC-002",
            "requirement_ids": ["R-002"],
            "title": "关键词筛选",
            "kind": "command",
            "command": [
                sys.executable, "-m", "pytest",
                "tests/acceptance/test_todos.py::test_r002_keyword_filter", "-q",
            ],
        },
        {
            "id": "TC-003",
            "requirement_ids": ["R-003"],
            "title": "错误提示",
            "kind": "command",
            "command": [
                sys.executable, "-m", "pytest",
                "tests/acceptance/test_todos.py::test_r003_error_hint", "-q",
            ],
        },
    ]


def make_package(
    tmp_path: Path,
    *,
    spec: dict[str, Any] | None = None,
    cases: list[dict[str, Any]] | None = None,
    frozen_files: dict[str, str] | None = None,
    with_tests: bool = True,
    name: str = "pkg",
    approved_by: str = "D",
    tests_content: str | None = None,
) -> tuple[dict[str, Any], Path]:
    """构建测试矩阵并冻结为变更包，返回 ``(matrix, package_dir)``。"""
    matrix = build_test_matrix(
        spec or SPEC,
        cases if cases is not None else default_cases(),
        approved_by=approved_by,
        frozen_files=frozen_files,
    )
    tests_root: Path | None = None
    if with_tests:
        tests_root = tmp_path / "d-tests"
        write_package_tests(tests_root)
        if tests_content is not None:
            (tests_root / "acceptance" / "test_todos.py").write_text(tests_content, encoding="utf-8")
    package = tmp_path / name
    create_package(
        package,
        spec=spec or SPEC,
        matrix=matrix,
        approved_by=approved_by,
        tests_dir=tests_root,
        notes="验收夹具",
    )
    return matrix, package


def rewrite_zip(
    source: Path,
    destination: Path,
    *,
    replace: dict[str, bytes] | None = None,
    remove: set[str] | None = None,
    extra: dict[str, bytes] | None = None,
) -> Path:
    """复制并篡改 zip 条目，用于构造篡改与越界反例。"""
    replace = replace or {}
    remove = remove or set()
    extra = extra or {}
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(destination, "w") as rewritten:
        for info in original.infolist():
            if info.filename in remove:
                continue
            data = replace.get(info.filename, original.read(info.filename))
            rewritten.writestr(info, data)
        for name, data in extra.items():
            rewritten.writestr(name, data)
    return destination


def write_json_file(path: Path, data: Any) -> Path:
    write_json(path, data)
    return path


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
