"""整合编排层测试：端到端流水线、证据链回放、门禁与断点续跑。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from delivery_helpers import SPEC, make_package, write_target

from se_agent.pipeline import Pipeline, PipelineError
from se_agent.pipeline.gates import Stage, StageGate
from se_agent.pipeline.stages import default_stages


def _write_spec(path: Path, spec: dict | None = None) -> Path:
    path.write_text(json.dumps(spec or SPEC, ensure_ascii=False), encoding="utf-8")
    return path


def _write_plan(path: Path) -> Path:
    plan = {
        "plan_id": "PLAN-FIXTURE",
        "spec_id": "DS-FIXTURE",
        "specification": json.dumps(SPEC, ensure_ascii=False),
        "requirement_ids": ["R-001", "R-002", "R-003"],
        "tasks": [
            {
                "id": "T-001",
                "name": "待办服务",
                "type": "code",
                "owner": "C",
                "requirements": ["R-001", "R-002", "R-003"],
                "depends_on": [],
                "outputs": ["app.py", "server.py"],
                "acceptance": ["GET /api/todos 返回非空数组"],
            }
        ],
    }
    path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 阶段与门禁
# ---------------------------------------------------------------------------

def test_default_stages_are_three_and_acyclic():
    stages = default_stages()
    assert [s.name for s in stages] == ["requirements", "orchestration", "delivery"]
    gate = StageGate(stages)
    gate.validate()  # 不抛异常即无环、无未知依赖
    assert [s.name for s in gate.execution_order()] == ["requirements", "orchestration", "delivery"]


def test_stage_gate_rejects_unknown_dependency():
    gate = StageGate([Stage("a", run=lambda c: {}, gate=lambda c, r: None,
                            deps=["missing"])])
    with pytest.raises(PipelineError):
        gate.validate()


def test_stage_gate_rejects_cycle():
    a = Stage("a", run=lambda c: {}, gate=lambda c, r: None, deps=["b"])
    b = Stage("b", run=lambda c: {}, gate=lambda c, r: None, deps=["a"])
    with pytest.raises(PipelineError):
        StageGate([a, b]).validate()


# ---------------------------------------------------------------------------
# 端到端流水线
# ---------------------------------------------------------------------------

def test_full_pipeline_runs_three_stages(tmp_path):
    spec_path = _write_spec(tmp_path / "spec.json")
    plan_path = _write_plan(tmp_path / "plan.json")
    target = write_target(tmp_path / "target")
    p = Pipeline("t-full", stages=default_stages(), data_dir=tmp_path / "data")
    state = p.run(spec_path=str(spec_path), plan_path=str(plan_path), target_dir=str(target))
    assert state.finished is True
    assert state.stages_completed == ["requirements", "orchestration", "delivery"]
    assert state.failed_stage is None


def test_pipeline_stops_at_no_spec_and_no_idea(tmp_path):
    p = Pipeline("t-empty", stages=default_stages(), data_dir=tmp_path / "data")
    state = p.run()
    assert state.finished is False
    assert state.failed_stage == "requirements"
    assert "设计规格" in (state.failure_reason or "")


def test_pipeline_generates_spec_from_idea(tmp_path):
    p = Pipeline("t-idea", stages=default_stages(), data_dir=tmp_path / "data")
    state = p.run(idea="做一个校园自习空间查询的网页工具")
    # requirements 阶段从 idea 论证生成规格并过门禁；
    # orchestration 因无计划且无模型密钥而失败，是预期边界。
    assert "requirements" in state.stages_completed
    summary = state.results["requirements"]["summary"]
    assert summary["requirements"] > 0
    assert summary["generated_from_idea"]


def test_pipeline_stops_at_invalid_plan(tmp_path):
    spec_path = _write_spec(tmp_path / "spec.json")
    bad_plan = tmp_path / "bad-plan.json"
    bad_plan.write_text(json.dumps({"plan_id": "X", "tasks": []}), encoding="utf-8")
    p = Pipeline("t-badplan", stages=default_stages(), data_dir=tmp_path / "data")
    state = p.run(spec_path=str(spec_path), plan_path=str(bad_plan))
    assert state.finished is False
    assert state.failed_stage == "orchestration"


# ---------------------------------------------------------------------------
# 断点续跑与证据链
# ---------------------------------------------------------------------------

def test_resume_skips_completed_stages(tmp_path):
    spec_path = _write_spec(tmp_path / "spec.json")
    plan_path = _write_plan(tmp_path / "plan.json")
    target = write_target(tmp_path / "target")
    data_dir = tmp_path / "data"
    p = Pipeline("t-resume", stages=default_stages(), data_dir=data_dir)
    first = p.run(spec_path=str(spec_path), plan_path=str(plan_path), target_dir=str(target))
    assert first.finished is True

    steps_before = len(p.record.steps())
    # 续跑：已完成的阶段被跳过，不应新增步骤
    p2 = Pipeline("t-resume", stages=default_stages(), data_dir=data_dir)
    second = p2.resume()
    assert second.finished is True
    assert len(p2.record.steps()) == steps_before


def test_resume_after_mid_failure_restores_context(tmp_path, monkeypatch):
    """上次因缺 plan 停在 orchestration，resume 补 plan 后续跑且不重跑 requirements。"""
    # 隔离模型：不带 plan 时 orchestration 会尝试 LLM 分解，这里让它稳定失败。
    import se_agent.orchestration.quality as quality

    def _boom(spec_json):
        raise RuntimeError("无计划且模型不可用（测试桩）")

    monkeypatch.setattr(quality, "quality_decompose", _boom)

    spec_path = _write_spec(tmp_path / "spec.json")
    target = write_target(tmp_path / "target")
    data_dir = tmp_path / "data"
    p = Pipeline("t-midfail", stages=default_stages(), data_dir=data_dir)
    # 不带 plan：requirements 成功，orchestration 因缺计划失败。
    first = p.run(spec_path=str(spec_path), target_dir=str(target))
    assert first.finished is False
    assert first.failed_stage == "orchestration"

    req_steps_before = len([s for s in p.record.steps() if s.stage == "requirements"])
    plan_path = _write_plan(tmp_path / "plan.json")

    p2 = Pipeline("t-midfail", stages=default_stages(), data_dir=data_dir)
    second = p2.resume(plan_path=str(plan_path))
    assert second.finished is True
    assert second.stages_completed == ["requirements", "orchestration", "delivery"]
    # requirements 阶段不应新增任何步骤（复用了证据链里已有的 spec 结果）。
    req_steps_after = len([s for s in p2.record.steps() if s.stage == "requirements"])
    assert req_steps_after == req_steps_before


def test_resume_inputs_can_be_overridden(tmp_path, monkeypatch):
    """旧 run 记录了坏 plan 路径，resume 用好 plan 覆盖后成功。"""
    import se_agent.orchestration.quality as quality

    def _boom(spec_json):
        raise RuntimeError("无计划（测试桩）")

    monkeypatch.setattr(quality, "quality_decompose", _boom)

    spec_path = _write_spec(tmp_path / "spec.json")
    target = write_target(tmp_path / "target")
    bad_plan = tmp_path / "bad-plan.json"
    bad_plan.write_text(json.dumps({"plan_id": "X", "tasks": []}), encoding="utf-8")
    data_dir = tmp_path / "data"

    p = Pipeline("t-override", stages=default_stages(), data_dir=data_dir)
    first = p.run(spec_path=str(spec_path), plan_path=str(bad_plan), target_dir=str(target))
    assert first.failed_stage == "orchestration"

    good_plan = _write_plan(tmp_path / "good-plan.json")
    p2 = Pipeline("t-override", stages=default_stages(), data_dir=data_dir)
    second = p2.resume(plan_path=str(good_plan))
    assert second.finished is True
    assert second.stages_completed == ["requirements", "orchestration", "delivery"]


def test_record_is_append_only_and_verifiable(tmp_path):
    spec_path = _write_spec(tmp_path / "spec.json")
    plan_path = _write_plan(tmp_path / "plan.json")
    target = write_target(tmp_path / "target")
    p = Pipeline("t-record", stages=default_stages(), data_dir=tmp_path / "data")
    p.run(spec_path=str(spec_path), plan_path=str(plan_path), target_dir=str(target))

    report = p.record.verify()
    assert report["ok"] is True
    assert report["steps"] == 9  # 每阶段 3 步：start / run / gate

    summary = p.record.summary()
    assert summary["run_id"] == "t-record"
    assert summary["stages"]["delivery"]["ok"] == 2


def test_record_detects_tampering(tmp_path):
    spec_path = _write_spec(tmp_path / "spec.json")
    plan_path = _write_plan(tmp_path / "plan.json")
    target = write_target(tmp_path / "target")
    p = Pipeline("t-tamper", stages=default_stages(), data_dir=tmp_path / "data")
    p.run(spec_path=str(spec_path), plan_path=str(plan_path), target_dir=str(target))

    rec_path = p.record.path
    lines = rec_path.read_text(encoding="utf-8").splitlines()
    lines[1] = "corrupted {{{"
    rec_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    report = p.record.verify()
    assert report["ok"] is False
    assert any("无法解析" in prob for prob in report["problems"])


# ---------------------------------------------------------------------------
# delivery 阶段：交付验收（C/D 线互操作）
# ---------------------------------------------------------------------------

def test_delivery_stage_with_acceptance_package(tmp_path):
    spec_path = _write_spec(tmp_path / "spec.json")
    plan_path = _write_plan(tmp_path / "plan.json")
    target = write_target(tmp_path / "target")
    _, package = make_package(tmp_path)
    p = Pipeline("t-accept", stages=default_stages(), data_dir=tmp_path / "data")
    state = p.run(
        spec_path=str(spec_path),
        plan_path=str(plan_path),
        target_dir=str(target),
        package_dir=str(package),
    )
    assert state.finished is True
    result = state.results["delivery"]
    assert result["acceptance"] is not None
    assert result["summary"]["acceptance"] == "passed"
