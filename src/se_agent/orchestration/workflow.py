"""Versioned approval and restart boundary shared by B and downstream callers."""
import json
import os
from pathlib import Path

from se_agent.core.storage import Store

from .contracts import content_hash
from .plan import PlanError, validate_plan


def ledger_path():
    return Path(os.environ.get("SE_AGENT_DATA_DIR", "data")).resolve() / "run-ledger.sqlite3"


def baseline(plan):
    raw = {k: v for k, v in plan.items() if k not in {"confirmed_by", "ledger_receipt"}}
    return content_hash(raw["specification"]), content_hash(raw)


def verify_receipt(db, plan):
    receipt = plan["ledger_receipt"]
    if not isinstance(receipt, dict) or not isinstance(receipt.get("decision"), dict) or not {
        "run_id", "generation", "approval_hash"
    }.issubset(receipt):
        raise PlanError("审批记录格式无效")
    row = db.execute("SELECT * FROM ledger.flow_heads WHERE run_id=?", (receipt["run_id"],)).fetchone()
    if not row or not row["approval_hash"] or (
        row["generation"], row["approval_hash"], row["spec_hash"], row["plan_hash"]
    ) != (receipt["generation"], receipt["approval_hash"], *baseline(plan)):
        raise PlanError("审批已失效，需重新确认当前规格和计划")
    if content_hash(receipt["decision"]) != row["approval_hash"] or (
        receipt["decision"]["reviewer"] != plan.get("confirmed_by")
    ):
        raise PlanError("审批记录不匹配")


class Workflow:
    def __init__(self, run_id, store=None):
        if not run_id.strip():
            raise PlanError("缺少运行编号")
        self.run_id = run_id
        self.store = store or Store(ledger_path())

    def decide(self, plan, decision, *, expected_generation):
        validate_plan(plan)
        if not decision["reviewer"].strip() or decision["decision"] not in {"approved", "returned"}:
            raise PlanError("审批人或审批决定无效")
        spec, digest = baseline(plan)
        approved = decision["decision"] == "approved"
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT * FROM flow_heads WHERE run_id=?", (self.run_id,)).fetchone()
            old = row["generation"] if row else 0
            if old != expected_generation:
                raise PlanError("上游版本已改变，请刷新后重新核对")
            version = old + 1
            record = {**decision, "spec_hash": spec, "plan_hash": digest,
                      "run_id": self.run_id, "generation": version}
            approval = content_hash(record)
            db.execute("UPDATE node_events SET invalidated_at=CURRENT_TIMESTAMP "
                       "WHERE run_id=? AND invalidated_at IS NULL", (self.run_id,))
            db.execute("INSERT OR REPLACE INTO flow_heads VALUES (?,?,?,?,?)",
                       (self.run_id, version, spec, digest, approval if approved else None))
            db.execute("INSERT INTO flow_decisions VALUES (?,?,?)",
                       (self.run_id, version, json.dumps(record, ensure_ascii=False)))
            for node, before, after, status in [
                ("planning", spec, digest, "completed"),
                ("approval", digest, approval, decision["decision"]),
            ]:
                db.execute("INSERT INTO node_events(run_id,generation,node,attempt,status,"
                           "input_hash,output_hash,finished_at) VALUES (?,?,?,1,?,?,?,CURRENT_TIMESTAMP)",
                           (self.run_id, version, node, status, before, after))
        return {"run_id": self.run_id, "generation": version,
                "approval_hash": approval, "decision": record}

    def current_decision(self, plan):
        with self.store.connect() as db:
            row = db.execute(
                "SELECT * FROM flow_heads JOIN flow_decisions USING(run_id,generation) "
                "WHERE run_id=?", (self.run_id,)
            ).fetchone()
        if not row or (row["spec_hash"], row["plan_hash"]) != baseline(plan):
            return None
        decision = json.loads(row["payload"])
        if decision["decision"] == "approved" and content_hash(decision) != row["approval_hash"]:
            raise PlanError("台账审批摘要不匹配")
        return {**decision, "receipt": {"run_id": self.run_id, "generation": row["generation"],
                                        "approval_hash": content_hash(decision), "decision": decision}}

    def invalidate(self, *, expected_generation):
        """Notify the ledger when upstream rework starts before a replacement plan exists."""
        with self.store.connect(write=True) as db:
            changed = db.execute(
                "UPDATE flow_heads SET generation=generation+1,approval_hash=NULL "
                "WHERE run_id=? AND generation=?", (self.run_id, expected_generation)
            )
            if not changed.rowcount:
                raise PlanError("运行版本已改变")
            db.execute("UPDATE node_events SET invalidated_at=CURRENT_TIMESTAMP "
                       "WHERE run_id=? AND invalidated_at IS NULL", (self.run_id,))
            db.execute("INSERT INTO node_events(run_id,generation,node,attempt,status,input_hash,"
                       "finished_at) SELECT run_id,generation,'rework',1,'invalidated',plan_hash,"
                       "CURRENT_TIMESTAMP FROM flow_heads WHERE run_id=?", (self.run_id,))

    def record_check(self, receipt, node, *, passed, manifest_hash, evidence):
        """Record downstream checks only for the currently approved generation."""
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT * FROM flow_heads WHERE run_id=?", (self.run_id,)).fetchone()
            if not row or not row["approval_hash"] or (
                self.run_id, row["generation"], row["approval_hash"]
            ) != (receipt["run_id"], receipt["generation"], receipt["approval_hash"]):
                raise PlanError("审批已失效")
            if not node or not manifest_hash or not evidence or type(passed) is not bool:
                raise PlanError("缺少检查证据")
            version = row["generation"]
            status = "passed" if passed else "failed"
            key = content_hash([node, status, manifest_hash, evidence])
            db.execute(
                "INSERT INTO node_events(run_id,generation,node,attempt,status,input_hash,"
                "output_hash,artifact_manifest_hash,evidence,event_key,finished_at) "
                "SELECT ?,?,?,COUNT(*)+1,?,?,?,?,?,?,CURRENT_TIMESTAMP FROM node_events "
                "WHERE run_id=? AND generation=? AND node=? "
                "ON CONFLICT(run_id,generation,event_key) DO NOTHING",
                (self.run_id, version, node, status, row["plan_hash"], key, manifest_hash,
                 evidence, key, self.run_id, version, node),
            )

    def open(self, plan, db_path, *, trial=False, recover=False):
        from .engine import Orchestrator

        receipt = plan.get("ledger_receipt")
        if not receipt or receipt["run_id"] != self.run_id:
            raise PlanError("计划未绑定本次运行")
        return Orchestrator(plan, db_path, trial=trial, recover_running=recover,
                            ledger=self.store.path)


def open_engine(plan, db_path, *, trial=False, recover_running=False):
    from .engine import Orchestrator

    if "ledger_receipt" in plan:
        if not isinstance(plan["ledger_receipt"], dict) or not plan["ledger_receipt"].get("run_id"):
            raise PlanError("审批记录格式无效")
        return Workflow(plan["ledger_receipt"]["run_id"]).open(
            plan, db_path, trial=trial, recover=recover_running)
    return Orchestrator(plan, db_path, trial=trial, recover_running=recover_running)
