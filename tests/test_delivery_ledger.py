"""D 线验收证据接入 B 线统一运行台账（可选桥接层）的行为测试。

台账接口尚未合入 main，因此用可注入的 fake flow 验证桥接逻辑，不依赖 B 线代码。
"""

from __future__ import annotations

import json

import pytest
from delivery_helpers import make_package, write_json_file, write_target

from se_agent.delivery import cli
from se_agent.delivery.acceptance import run_acceptance
from se_agent.delivery.ledger import (
    ACCEPTANCE_NODE,
    REVERIFY_NODE,
    LedgerError,
    acceptance_check_args,
    load_receipt,
    load_report,
    record_checks,
    verification_check_args,
)
from se_agent.delivery.verify import export_package, verify_package

RECEIPT = {"run_id": "RUN-001", "generation": 3, "approval_hash": "sha256:" + "a" * 64}


class FakeFlow:
    def __init__(self, run_id=None):
        self.run_id = run_id
        self.calls = []

    def record_check(self, receipt, node, *, passed, manifest_hash, evidence):
        self.calls.append({
            "receipt": receipt, "node": node, "passed": passed,
            "manifest_hash": manifest_hash, "evidence": evidence,
        })


def _evidence(tmp_path):
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    out = tmp_path / "reports"
    acceptance_path = out / "acceptance" / "acceptance.json"
    run_acceptance(target, package, output_dir=out / "acceptance")
    zip_path = tmp_path / "delivery.zip"
    export_package(target, zip_path)
    verification_path = out / "verify" / "verification.json"
    verify_package(
        zip_path, package, recorded_acceptance=acceptance_path,
        output_dir=out / "verify",
    )
    return {
        "acceptance": acceptance_path,
        "verification": verification_path,
        "package": package,
    }


def _plan_file(tmp_path):
    return write_json_file(tmp_path / "approved-plan.json", {
        "plan_id": "PLAN-001", "ledger_receipt": RECEIPT,
    })


def test_acceptance_args_map_to_ledger_check(tmp_path):
    paths = _evidence(tmp_path)
    acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))
    args = acceptance_check_args(acceptance)
    assert args["passed"] is True
    assert args["manifest_hash"] == acceptance["target_manifest_root_hash"]
    assert args["evidence"].startswith("acceptance.json#sha256:")
    assert args["evidence"] in acceptance_check_args(acceptance, report_path=paths["acceptance"])["evidence"]


def test_verification_args_map_to_ledger_check(tmp_path):
    paths = _evidence(tmp_path)
    verification = json.loads(paths["verification"].read_text(encoding="utf-8"))
    args = verification_check_args(verification)
    assert args["passed"] is True
    assert args["manifest_hash"] == verification["manifest"]["root_hash"]
    assert args["evidence"].startswith("verification.json#sha256:")


def test_args_reject_forged_or_stale_evidence(tmp_path):
    paths = _evidence(tmp_path)
    acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))
    verification = json.loads(paths["verification"].read_text(encoding="utf-8"))
    with pytest.raises(LedgerError, match="artifact_type 不正确"):
        acceptance_check_args(verification)
    with pytest.raises(LedgerError, match="artifact_type 不正确"):
        verification_check_args(acceptance)
    forged = {**acceptance, "acceptance_version": "9.9"}
    with pytest.raises(LedgerError, match="acceptance_version"):
        acceptance_check_args(forged)
    bad_hash = {**acceptance, "target_manifest_root_hash": "sha256:deadbeef"}
    with pytest.raises(LedgerError, match="sha256 哈希"):
        acceptance_check_args(bad_hash)
    no_conclusion = {key: value for key, value in acceptance.items() if key != "complete"}
    with pytest.raises(LedgerError, match="结论字段"):
        acceptance_check_args(no_conclusion)
    # 未通过的证据仍可登记（如实记为 failed），但不得伪装成通过。
    failed = {**acceptance, "status": "failed", "complete": False}
    assert acceptance_check_args(failed)["passed"] is False


def test_record_checks_submits_both_nodes_with_fake_flow(tmp_path):
    paths = _evidence(tmp_path)
    acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))
    verification = json.loads(paths["verification"].read_text(encoding="utf-8"))
    flow = FakeFlow()
    nodes = record_checks(RECEIPT, [
        (ACCEPTANCE_NODE, acceptance_check_args(acceptance)),
        (REVERIFY_NODE, verification_check_args(verification)),
    ], flow=flow)
    assert nodes == [ACCEPTANCE_NODE, REVERIFY_NODE]
    assert [call["node"] for call in flow.calls] == nodes
    assert all(call["receipt"] == RECEIPT and call["passed"] is True for call in flow.calls)
    assert all(call["manifest_hash"].startswith("sha256:") for call in flow.calls)
    with pytest.raises(LedgerError, match="没有可登记"):
        record_checks(RECEIPT, [], flow=flow)
    with pytest.raises(LedgerError, match="检查参数"):
        record_checks(RECEIPT, [("bad.node", {"passed": True})], flow=flow)


def test_load_receipt_from_plan_and_validation(tmp_path):
    plan = _plan_file(tmp_path)
    assert load_receipt(plan, from_plan=True) == RECEIPT
    with pytest.raises(LedgerError, match="缺少 ledger_receipt"):
        load_receipt(write_json_file(tmp_path / "no-receipt.json", {"plan_id": "P"}), from_plan=True)
    with pytest.raises(LedgerError, match="缺少字段"):
        load_receipt({"run_id": "RUN-001"})
    with pytest.raises(LedgerError, match="找不到审批凭据"):
        load_receipt(tmp_path / "missing.json")
    with pytest.raises(LedgerError, match="找不到验收记录"):
        load_report(tmp_path / "missing.json", "验收记录")


def test_missing_ledger_interface_raises_instead_of_silently_skipping(tmp_path, monkeypatch):
    paths = _evidence(tmp_path)
    acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))

    def unavailable():
        raise LedgerError("当前环境没有 Workflow.record_check（统一运行台账接口不可用），无法登记")

    monkeypatch.setattr("se_agent.delivery.ledger._load_workflow", unavailable)
    with pytest.raises(LedgerError, match="台账接口不可用"):
        record_checks(RECEIPT, [(ACCEPTANCE_NODE, acceptance_check_args(acceptance))])
    with pytest.raises(LedgerError, match="没有 record_check"):
        record_checks(RECEIPT, [(ACCEPTANCE_NODE, acceptance_check_args(acceptance))], flow=object())


def test_cli_ledger_registers_evidence_with_injected_workflow(tmp_path, monkeypatch, capsys):
    paths = _evidence(tmp_path)
    plan = _plan_file(tmp_path)
    fake = FakeFlow()

    def build(run_id):
        fake.run_id = run_id
        return fake

    monkeypatch.setattr("se_agent.delivery.ledger._load_workflow", lambda: build)
    assert cli.main([
        "ledger", "--receipt", str(plan), "--plan",
        "--acceptance", str(paths["acceptance"]),
        "--verification", str(paths["verification"]),
    ]) == 0
    out = capsys.readouterr().out
    assert "已登记台账检查" in out and ACCEPTANCE_NODE in out and REVERIFY_NODE in out
    assert [call["node"] for call in fake.calls] == [ACCEPTANCE_NODE, REVERIFY_NODE]
    assert fake.run_id == RECEIPT["run_id"]
    assert cli.main(["ledger", "--receipt", str(plan), "--plan"]) == 2


def test_real_workflow_records_acceptance_and_reverification(tmp_path):
    """B 线台账已合入 main：用真实 Workflow/Store 验证桥接能登记且受版本保护。"""
    from se_agent.core.storage import Store
    from se_agent.orchestration.plan import PlanError
    from se_agent.orchestration.workflow import Workflow

    plan = {
        "plan_id": "P-D-LEDGER", "specification": "design",
        "requirement_ids": ["R-001"],
        "tasks": [{
            "id": "H", "name": "review", "type": "human", "depends_on": [],
            "requirements": ["R-001"], "outputs": ["report.md"], "acceptance": ["check"],
        }],
    }
    store = Store(tmp_path / "ledger.db")
    flow = Workflow("run-d", store)
    receipt = flow.decide(plan, {"reviewer": "B", "decision": "approved"}, expected_generation=0)
    paths = _evidence(tmp_path)
    acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))
    verification = json.loads(paths["verification"].read_text(encoding="utf-8"))
    checks = [
        (ACCEPTANCE_NODE, acceptance_check_args(acceptance)),
        (REVERIFY_NODE, verification_check_args(verification)),
    ]
    assert record_checks(receipt, checks, flow=flow) == [ACCEPTANCE_NODE, REVERIFY_NODE]
    events = [event for event in store.node_events("run-d", current_only=True)
              if event["node"].startswith("acceptance.")]
    assert [event["node"] for event in events] == [ACCEPTANCE_NODE, REVERIFY_NODE]
    assert all(event["status"] == "passed" for event in events)
    assert events[0]["evidence"] == checks[0][1]["evidence"]
    assert events[0]["artifact_manifest_hash"] == checks[0][1]["manifest_hash"]
    # 同一代次相同结论/证据重复提交由台账 event_key 去重。
    record_checks(receipt, checks, flow=flow)
    assert len(store.node_events("run-d")) == 4
    # 上游返工失效后，旧凭据不能再登记下游证据（T3.4 的版本保护）。
    flow.invalidate(expected_generation=1)
    with pytest.raises(PlanError, match="审批已失效"):
        record_checks(receipt, checks, flow=flow)
