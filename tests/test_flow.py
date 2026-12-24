"""流程编排层（三主线一条龙）的离线测试。

覆盖：
- FlowStore：流程/阶段/产物/检查记录持久化。
- FlowEngine：线性推进、批准、编辑、驳回、重跑。
- 三线桥接：需求论证 → 任务编排 → 交付验收 全链路。
- FastAPI：端到端 HTTP 流程（含编辑与驳回路径）。
"""

from __future__ import annotations

import pytest

from se_agent.flow import FlowEngine, FlowError, FlowStore
from se_agent.flow.flow_store import (
    FLOW_DONE,
    STAGE_APPROVED,
    STAGE_AWAITING,
    STAGE_PENDING,
)


@pytest.fixture
def engine(tmp_path):
    store = FlowStore(str(tmp_path / "flow.sqlite3"))
    return FlowEngine(store, data_dir=str(tmp_path), mode="mock"), store


def _start_flow(store):
    return store.create_flow("做一个校园学习助手", name="校园助手")


# -- FlowStore -------------------------------------------------------------

def test_store_create_and_get(tmp_path):
    store = FlowStore(str(tmp_path / "flow.sqlite3"))
    flow = _start_flow(store)
    assert flow["current_stage"] == "requirements"
    assert store.get_flow(flow["flow_id"])["idea"] == "做一个校园学习助手"


def test_store_persists_across_instances(tmp_path):
    path = str(tmp_path / "flow.sqlite3")
    store1 = FlowStore(path)
    flow = _start_flow(store1)
    store2 = FlowStore(path)
    assert store2.get_flow(flow["flow_id"]) is not None


# -- FlowEngine：全链路 ----------------------------------------------------

def test_full_flow_with_reviews(engine):
    eng, store = engine
    flow = _start_flow(store)
    fid = flow["flow_id"]

    # 线一：推进 → 待检查 → 批准
    eng.advance(fid)
    assert store.get_stage(fid, "requirements")["status"] == STAGE_AWAITING
    eng.approve(fid, reviewer="A")
    assert store.get_stage(fid, "requirements")["status"] == STAGE_APPROVED
    assert store.get_flow(fid)["current_stage"] == "orchestration"

    # 线二：推进 → 编辑 → 批准
    eng.advance(fid)
    plan = store.get_stage(fid, "orchestration")["artifact"]
    assert plan["tasks"], "示例计划应含任务"
    plan["tasks"][0]["name"] = "实现核心功能（修订）"
    eng.edit(fid, plan, reviewer="B")
    assert store.get_stage(fid, "orchestration")["status"] == STAGE_APPROVED
    assert store.get_flow(fid)["current_stage"] == "delivery"

    # 线三：推进 → 批准 → 完成
    eng.advance(fid)
    assert store.get_stage(fid, "delivery")["status"] == STAGE_AWAITING
    eng.approve(fid, reviewer="D")
    assert store.get_flow(fid)["status"] == FLOW_DONE

    reviews = store.list_reviews(fid)
    assert [(r["stage"], r["action"]) for r in reviews] == [
        ("requirements", "approve"),
        ("orchestration", "edit"),
        ("delivery", "approve"),
    ]


def test_reject_returns_to_rerun(engine):
    eng, store = engine
    fid = _start_flow(store)["flow_id"]

    eng.advance(fid)  # 线一完成
    eng.reject(fid, reviewer="A", comment="需求不清，补充一下")
    stage = store.get_stage(fid, "requirements")
    assert stage["status"] == STAGE_PENDING
    # 可再次推进（重跑）
    eng.advance(fid)
    assert store.get_stage(fid, "requirements")["status"] == STAGE_AWAITING
    # 重跑次数 +1
    assert store.get_stage(fid, "requirements")["run_count"] >= 2


def test_edit_invalid_artifact_rejected(engine):
    eng, store = engine
    fid = _start_flow(store)["flow_id"]
    eng.advance(fid)
    with pytest.raises(FlowError):
        eng.edit(fid, {"not": "a valid spec"}, reviewer="A")
    # 编辑失败不改变状态，仍待检查
    assert store.get_stage(fid, "requirements")["status"] == STAGE_AWAITING


def test_cannot_approve_before_advance(engine):
    eng, store = engine
    fid = _start_flow(store)["flow_id"]
    with pytest.raises(FlowError):
        eng.approve(fid)


def test_cannot_advance_past_done(engine):
    eng, store = engine
    fid = _start_flow(store)["flow_id"]
    eng.advance(fid)
    eng.approve(fid)
    eng.advance(fid)
    eng.approve(fid)
    eng.advance(fid)
    eng.approve(fid)
    assert store.get_flow(fid)["status"] == FLOW_DONE
    with pytest.raises(FlowError):
        eng.advance(fid)


# -- 三线桥接：产物契约 ----------------------------------------------------

def test_requirements_artifact_is_contract(engine):
    eng, store = engine
    fid = _start_flow(store)["flow_id"]
    eng.advance(fid)
    artifact = store.get_stage(fid, "requirements")["artifact"]
    assert artifact["spec"]["spec_id"].startswith("DS-")
    assert artifact["requirements"]


def test_delivery_artifact_has_rtm(engine):
    eng, store = engine
    fid = _start_flow(store)["flow_id"]
    eng.advance(fid)
    eng.approve(fid)
    eng.advance(fid)
    eng.approve(fid)
    eng.advance(fid)
    artifact = store.get_stage(fid, "delivery")["artifact"]
    assert "matrix" in artifact
    assert "rtm" in artifact
    # 无交付目录时，验收应为 None（未伪造通过）
    assert artifact["acceptance"] is None
    assert artifact["rtm"]["complete"] is False


# -- FastAPI 端到端 --------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SE_AGENT_DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient

    import se_agent.flow.server as server

    # 重建单例，指向临时数据目录。
    server._store = FlowStore(str(tmp_path / "flow.sqlite3"))
    server._engine = FlowEngine(server._store, data_dir=str(tmp_path), mode="mock")
    return TestClient(server.app)


def test_api_full_flow(client):
    r = client.get("/")
    assert r.status_code == 200

    r = client.post("/api/flows", json={"idea": "做一个校园学习助手"})
    assert r.status_code == 200
    fid = r.json()["flow_id"]

    # 推进 + 批准三线
    for reviewer in ("A", "B", "D"):
        r = client.post(f"/api/flows/{fid}/advance")
        assert r.status_code == 200
        r = client.post(f"/api/flows/{fid}/approve", json={"reviewer": reviewer})
        assert r.status_code == 200

    r = client.get(f"/api/flows/{fid}")
    assert r.json()["flow"]["status"] == "done"


def test_api_edit_and_reject(client):
    r = client.post("/api/flows", json={"idea": "做一个校园学习助手"})
    fid = r.json()["flow_id"]

    client.post(f"/api/flows/{fid}/advance")
    # 编辑
    data = client.get(f"/api/flows/{fid}").json()
    spec = data["stages"]["requirements"]["artifact"]
    spec["spec"]["title"] = "校园学习助手（修订）"
    r = client.post(f"/api/flows/{fid}/edit", json={"artifact": spec, "reviewer": "A"})
    assert r.status_code == 200
    assert r.json()["flow"]["current_stage"] == "orchestration"

    # 线二：推进后驳回
    client.post(f"/api/flows/{fid}/advance")
    r = client.post(f"/api/flows/{fid}/reject", json={"reviewer": "B", "comment": "计划不完整"})
    assert r.status_code == 200
    assert r.json()["stages"]["orchestration"]["status"] == "pending"


def test_api_invalid_edit_returns_422(client):
    r = client.post("/api/flows", json={"idea": "做一个校园学习助手"})
    fid = r.json()["flow_id"]
    client.post(f"/api/flows/{fid}/advance")
    r = client.post(f"/api/flows/{fid}/edit", json={"artifact": {"bad": True}})
    assert r.status_code == 422


# -- target_dir 打通交付验收 ----------------------------------------------

def test_store_target_dir_roundtrip(tmp_path):
    store = FlowStore(str(tmp_path / "flow.sqlite3"))
    flow = store.create_flow("做一个校园学习助手", target_dir="/some/dir")
    assert flow["target_dir"] == "/some/dir"
    store.set_target_dir(flow["flow_id"], "/other/dir")
    assert store.get_flow(flow["flow_id"])["target_dir"] == "/other/dir"
    # 清空
    store.set_target_dir(flow["flow_id"], "")
    assert store.get_flow(flow["flow_id"])["target_dir"] == ""


def test_store_migrates_old_schema(tmp_path):
    """旧库（无 target_dir 列）初始化后自动补列且不丢数据。"""
    import sqlite3

    path = str(tmp_path / "old.sqlite3")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE flows (flow_id TEXT PRIMARY KEY, idea TEXT NOT NULL, name TEXT,"
        " status TEXT NOT NULL, current_stage TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL)"
    )
    conn.execute(
        "INSERT INTO flows VALUES ('f1', '旧想法', '旧名', 'active', 'requirements', 1.0, 1.0)"
    )
    conn.commit()
    conn.close()

    store = FlowStore(path)
    flow = store.get_flow("f1")
    assert flow["idea"] == "旧想法"
    assert flow["target_dir"] == ""


def test_delivery_with_target_dir_runs_acceptance(engine, tmp_path):
    """设置 target_dir 后交付验收真正闭环（acceptance 非空）。"""
    from delivery_helpers import write_target

    eng, store = engine
    target = write_target(tmp_path / "target")
    fid = store.create_flow("做一个校园学习助手", target_dir=str(target))["flow_id"]

    eng.advance(fid)
    eng.approve(fid)
    eng.advance(fid)
    eng.approve(fid)
    eng.advance(fid)

    artifact = store.get_stage(fid, "delivery")["artifact"]
    assert artifact["acceptance"] is not None
    assert "matrix" in artifact


def test_target_dir_invalid_returns_422(client, tmp_path):
    """target_dir 指向不存在目录 → 422 且文案含路径。"""
    from delivery_helpers import write_target

    target = write_target(tmp_path / "target")
    r = client.post("/api/flows", json={"idea": "做一个校园学习助手"})
    fid = r.json()["flow_id"]
    client.post(f"/api/flows/{fid}/advance")
    client.post(f"/api/flows/{fid}/approve", json={"reviewer": "A"})
    client.post(f"/api/flows/{fid}/advance")
    client.post(f"/api/flows/{fid}/approve", json={"reviewer": "B"})

    # 设置一个不存在的目录
    r = client.post(f"/api/flows/{fid}/target", json={"target_dir": str(tmp_path / "nope")})
    assert r.status_code == 200
    r = client.post(f"/api/flows/{fid}/advance")
    assert r.status_code == 422
    assert "交付目录" in r.json()["detail"]
    # 目录存在但缺 manifest.json 也应拒绝
    (tmp_path / "empty-dir").mkdir()
    client.post(f"/api/flows/{fid}/target", json={"target_dir": str(tmp_path / "empty-dir")})
    r = client.post(f"/api/flows/{fid}/advance")
    assert r.status_code == 422
    assert "manifest.json" in r.json()["detail"]
    del target


# -- 状态机原子性与崩溃恢复 -----------------------------------------------

def test_concurrent_advance_only_one_wins(engine):
    """并发 advance 同一阶段：恰好一个成功，另一个被 claim_stage 拒绝。"""
    import threading

    eng, store = engine
    fid = store.create_flow("做一个校园学习助手")["flow_id"]

    results: list[str] = []
    lock = threading.Lock()

    def worker():
        try:
            eng.advance(fid)
            with lock:
                results.append("ok")
        except FlowError:
            with lock:
                results.append("flowerror")

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(results) == ["flowerror", "ok"]
    # 恰好执行一次（run_count 只 +1）
    assert store.get_stage(fid, "requirements")["run_count"] == 1
    # 最终停在 awaiting_review（成功的那个正常走完）
    assert store.get_stage(fid, "requirements")["status"] == STAGE_AWAITING


def test_recover_running_resets_to_failed(tmp_path):
    from se_agent.flow.flow_store import STAGE_RUNNING

    store = FlowStore(str(tmp_path / "flow.sqlite3"))
    flow = store.create_flow("做一个校园学习助手")
    fid = flow["flow_id"]
    # 手工把 requirements 置为 running（模拟崩溃遗留）
    store.claim_stage(fid, "requirements")
    assert store.get_stage(fid, "requirements")["status"] == STAGE_RUNNING

    # 重建引擎触发 recover_running
    FlowEngine(store, data_dir=str(tmp_path), mode="mock")
    stage = store.get_stage(fid, "requirements")
    assert stage["status"] == "failed"
    assert "中断" in stage["error"]


def test_server_entrypoint_importable(tmp_path, monkeypatch):
    """server 模块可导入，main() 走 uvicorn.run 且参数正确。"""
    import se_agent.flow.server as server

    captured: dict = {}

    def _fake_run(target, **kwargs):
        captured["target"] = target
        captured.update(kwargs)

    monkeypatch.setattr(server, "uvicorn_run", _fake_run)
    monkeypatch.setenv("SE_AGENT_DATA_DIR", str(tmp_path))
    server._store = FlowStore(str(tmp_path / "flow.sqlite3"))
    server._engine = FlowEngine(server._store, data_dir=str(tmp_path), mode="mock")

    server.main()
    assert captured["target"] == "se_agent.flow.server:app"
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 8511
