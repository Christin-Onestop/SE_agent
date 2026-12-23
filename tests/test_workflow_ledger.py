from copy import deepcopy

import pytest

from se_agent.core.storage import Store
from se_agent.orchestration.plan import PlanError
from se_agent.orchestration.workflow import Workflow


def sample():
    return {"plan_id": "P", "specification": "design", "requirement_ids": ["R-1"],
            "tasks": [{"id": "H", "name": "review", "type": "human", "depends_on": [],
                       "requirements": ["R-1"], "outputs": ["report.md"], "acceptance": ["check"]}]}


def approve(flow, plan, version):
    receipt = flow.decide(plan, {"reviewer": "B", "decision": "approved"},
                          expected_generation=version)
    return {**plan, "confirmed_by": "B", "ledger_receipt": receipt}


@pytest.mark.parametrize("field", ["specification", "plan_id"])
def test_change_blocks_old_approval_and_live_worker(tmp_path, field):
    flow = Workflow("demo", Store(tmp_path / "ledger.db"))
    original = approve(flow, sample(), 0)
    engine = flow.open(original, tmp_path / "board.db")
    engine.start("H")
    edited = deepcopy(original)
    edited[field] += "2"
    with pytest.raises(PlanError):
        flow.open(edited, tmp_path / "tampered.db")
    approve(flow, {**sample(), field: "new"}, 1)
    with pytest.raises(PlanError):
        engine.submit_result("H", "stale")
    with pytest.raises(PlanError):
        approve(flow, sample(), 1)
    approve(flow, sample(), 2)
    with pytest.raises(PlanError):
        flow.open(original, tmp_path / "board.db")
    assert all(e["invalidated_at"] for e in flow.store.node_events("demo") if e["generation"] < 3)
    assert len(flow.store.node_events("demo", current_only=True)) == 2


def test_reopen_is_idempotent(tmp_path):
    flow = Workflow("demo", Store(tmp_path / "ledger.db"))
    plan = approve(flow, sample(), 0)
    db = tmp_path / "board.db"
    engine = flow.open(plan, db)
    engine.start("H")
    flow.open(plan, db, recover=True)
    events = flow.store.node_events("demo")
    flow.open(plan, db, recover=True)
    assert events == flow.store.node_events("demo")
    assert events[-1]["attempt"] == 1
    assert events[-1]["tokens"] is None



def test_evidence_replay_and_invalidation(tmp_path):
    store = Store(tmp_path / "ledger.db")
    flow = Workflow("run", store)
    plan = approve(flow, sample(), 0)
    receipt = plan["ledger_receipt"]
    assert Workflow("run", Store(store.path)).current_decision(sample())["receipt"] == receipt
    for _ in range(2):
        flow.record_check(receipt, "acceptance.http", passed=True,
                          manifest_hash="sha256:demo", evidence="run.log")
    assert len(store.node_events("run")) == 3
    flow.invalidate(expected_generation=1)
    assert flow.current_decision(sample()) is None
    assert [r["node"] for r in store.node_events("run", current_only=True)] == ["rework"]
    with pytest.raises(PlanError):
        flow.record_check(receipt, "acceptance.http", passed=True,
                          manifest_hash="sha256:demo", evidence="run.log")


def test_trial_usage_and_manifest(tmp_path, monkeypatch):
    from se_agent.orchestration import agent_executor
    from se_agent.orchestration.agent import response_tokens

    def fake(prompt, *, capture):
        response_tokens.set(17)
        return {"files": {"report.md": "ok"}}, "{}"

    monkeypatch.setattr(agent_executor, "request_json", fake)
    flow = Workflow("demo", Store(tmp_path / "ledger.db"))
    plan = sample()
    plan["tasks"][0]["type"] = "doc"
    plan = approve(flow, plan, 0)
    trial = flow.open(plan, tmp_path / "trial.db", trial=True)
    agent_executor.run_trial(trial, plan, tmp_path / "out")
    events = flow.store.node_events("demo")
    assert sum(e["tokens"] or 0 for e in events) == 17
    assert events[-1]["artifact_manifest_hash"].startswith("sha256:")
    assert events[-1]["node"] == "trial.H"
