"""需求论证引擎测试：idea 经多角色论证收敛为设计规格（mock 模式离线跑通）。"""

from __future__ import annotations

import pytest

from se_agent.core.schemas import Decision, Objection, RunConfig
from se_agent.pipeline.requirements_engine import RequirementsEngine, RequirementsError
from se_agent.requirements import decision_policy


def test_engine_generates_spec_from_idea(tmp_path):
    engine = RequirementsEngine(tmp_path / "data")
    outcome = engine.run("做一个校园自习空间查询的网页工具")
    assert outcome["status"] == "completed"
    spec = outcome["spec"]
    assert spec.title
    assert len(spec.requirements) >= 1
    assert len(spec.modules) >= 1
    # 每条需求都有编号、优先级、描述和验收标准
    for req in spec.requirements:
        assert req.id
        assert req.priority in {"Must", "Should", "Could"}
        assert req.description
        assert req.acceptance


def test_engine_records_convergence_evidence(tmp_path):
    engine = RequirementsEngine(tmp_path / "data")
    outcome = engine.run("做一个校园自习空间查询的网页工具")
    board = outcome["board"]
    # 论证过程中留下了候选、评分、签核与设计决策的证据
    assert board.options
    assert board.scores
    assert board.signoffs
    assert board.proposal is not None
    assert board.deliberation.design_decisions
    # 选中的设计决策已批准，供规格溯源
    approved = [d for d in board.deliberation.design_decisions if d.status == "approved"]
    assert approved


def test_engine_rejects_empty_idea(tmp_path):
    engine = RequirementsEngine(tmp_path / "data")
    with pytest.raises(RequirementsError):
        engine.run("   ")


def test_engine_uses_given_config(tmp_path):
    config = RunConfig(mode="mock", max_calls=32)
    engine = RequirementsEngine(tmp_path / "data", config=config)
    assert engine.config.mode == "mock"
    assert engine.config.max_calls == 32


def test_decision_policy_enabled_sets_delegated_flag(tmp_path):
    """开启决策策略时，黑板 delegated_decisions 置位，收敛走 preflight 更严判定。"""
    config = RunConfig(mode="mock", decision_policy=True)
    engine = RequirementsEngine(tmp_path / "data", config=config)
    outcome = engine.run("做一个校园自习空间查询的网页工具")
    assert outcome["board"].deliberation.delegated_decisions is True
    # mock 固定异议未被消解，决策策略如实报告（不伪造收敛）
    assert outcome["status"] in {"completed", "partial"}


def test_decision_policy_disabled_completes(tmp_path):
    """默认关闭决策策略时，走 legacy evaluate 路径正常收敛产出规格。"""
    engine = RequirementsEngine(tmp_path / "data")
    outcome = engine.run("做一个校园自习空间查询的网页工具")
    assert outcome["board"].deliberation.delegated_decisions is False
    assert outcome["status"] == "completed"
    assert outcome["spec"].title


def test_adjudicate_resolves_p1_objection_and_records_decision():
    """裁决门核心：有 P1 级异议时，adjudicate 产出裁决决策并把异议移入已裁决。"""
    from requirement_helpers import candidates

    board = candidates()
    option = board.options[0]
    board.deliberation.delegated_decisions = True
    issue = Objection(
        id="OBJ-P1", option_id=option.id, option_version=option.version, author="devil",
        severity="major", kind="technical", blocking_level="P1",
        decision_owner="decision_owner",
        reason="并发写入有冲突风险。", action="验证冲突写入并保留设计边界。",
    )
    board.objections.append(issue)
    selection = Decision(
        id="DEC-001", kind="select", actor="orchestrator", answered_at=1,
        value={"option_id": option.id, "option_version": option.version},
        reason="按硬约束与评分筛选。",
    )
    board.decisions.append(selection)
    board.deliberation.frozen_option = option.id
    board.deliberation.frozen_version = option.version

    result = decision_policy.adjudicate(board, option, selection, roles=("devil",))

    assert result is not None
    assert result.kind == "adjudicate"
    assert issue.status == "adjudicated"
    assert issue.decision_id == result.id
