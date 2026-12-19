"""校园自习空间参考实现 · 独立测试（离线，不调模型）。

对照样例规格 `examples/specs/campus-study-design.json` 的验收条件与接口契约：
- 数据层：≥3 楼宇、4 时段、≥8 条记录，覆盖全部楼宇与时段，字段齐全（R-004 数据假设）。
- 服务层：GET /api/spaces 返回 200 且 JSON 数组非空，字段与前端一致（R-004）。
- 前端：静态文件存在，包含来源/更新时间展示（R-005）。

通过启动真实的 ``http.server`` 在临时端口做接口验证，全程无网络外呼。
"""

from __future__ import annotations

import importlib.util
import json
import threading
import urllib.request
from pathlib import Path

import pytest

DELIV = Path(__file__).resolve().parents[1] / "examples" / "deliverables" / "campus-study"
STATIC = DELIV / "static"

REQUIRED_FIELDS = ["id", "name", "building", "hours", "source", "updated_at"]


def _load_data_module():
    spec = importlib.util.spec_from_file_location("campus_study_data", DELIV / "data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_data_module_satisfies_assumptions():
    data = _load_data_module()
    spaces = data.list_spaces()
    buildings = data.list_buildings()
    hours = data.list_hours()
    assert len(buildings) >= 3
    assert len(hours) >= 4
    assert len(spaces) >= 8
    ids = [item["id"] for item in spaces]
    assert len(ids) == len(set(ids)), "记录编号必须唯一"
    assert set(buildings) == {item["building"] for item in spaces}
    assert set(hours) == {item["hours"] for item in spaces}, "必须覆盖全部时段"
    for item in spaces:
        assert set(item) == set(REQUIRED_FIELDS)
        assert all(item[field] for field in REQUIRED_FIELDS), "字段不得为空"


def test_data_is_read_only_shallow_copy():
    data = _load_data_module()
    first = data.list_spaces()
    first[0]["name"] = "被篡改"
    assert data.list_spaces()[0]["name"] != "被篡改", "外部修改不应污染内置数据"


def test_static_files_exist():
    for name in ("index.html", "app.js", "style.css"):
        assert (STATIC / name).is_file(), f"缺少静态文件 {name}"
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "来源" in html and "更新时间" in html


@pytest.fixture()
def running_server():
    spec = importlib.util.spec_from_file_location("campus_study_server", DELIV / "server.py")
    server_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server_mod)
    server = server_mod.make_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _get_json(port: int, path: str):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def test_api_spaces_returns_200_and_nonempty_json(running_server):
    _, port = running_server
    status, payload = _get_json(port, "/api/spaces")
    assert status == 200
    assert isinstance(payload, list) and payload
    for item in payload:
        assert set(item) == set(REQUIRED_FIELDS)


def test_api_serves_index_page(running_server):
    _, port = running_server
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert "校园自习空间查询" in body


def test_api_blocks_path_traversal(running_server):
    _, port = running_server
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(
            f"http://127.0.0.1:{port}/../data.py", timeout=10
        )
    assert exc_info.value.code == 404
