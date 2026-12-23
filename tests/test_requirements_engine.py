"""需求论证引擎测试：idea 经多角色论证收敛为设计规格（mock 模式离线跑通）。"""

from __future__ import annotations

import pytest

from se_agent.core.schemas import RunConfig
from se_agent.pipeline.requirements_engine import RequirementsEngine, RequirementsError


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
