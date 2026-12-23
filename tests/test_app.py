"""顶层整合工作台 app.py 的离线测试。

覆盖可脱离 Streamlit 运行环境测试的纯逻辑：页签路由、运行台账读取、
证据回放摘要。渲染函数依赖 ``st`` 上下文，在 bare mode 下验证导入与
纯函数即可，不启动真实 server。
"""

from __future__ import annotations

import se_agent.app as app
from se_agent.pipeline.pipeline import Pipeline
from se_agent.pipeline.stages import default_stages


def test_pages_cover_three_lines():
    """四个页签对应三主线 + 总览。"""
    assert list(app.PAGES.keys()) == ["总览", "需求论证", "端到端流水线", "运行台账"]
    assert set(app.PAGES.values()) == {"overview", "requirements", "pipeline", "ledger"}


def test_data_dir_resolves_to_repo_data():
    """数据目录默认指向仓库根 data/，且可用环境变量覆盖。"""
    assert app.DEFAULT_DATA_DIR.endswith("data")
    assert app._data_dir() == app.DEFAULT_DATA_DIR


def test_list_runs_empty_when_missing(tmp_path):
    """目录不存在时返回空列表，不抛异常。"""
    assert app._list_runs(tmp_path / "nope") == []


def test_list_runs_returns_dirs_with_record(tmp_path):
    """只列出含 run-record.jsonl 的目录，按名称倒序。"""
    runs = tmp_path / "runs"
    (runs / "run-b").mkdir(parents=True)
    (runs / "run-b" / "run-record.jsonl").write_text("{}", encoding="utf-8")
    (runs / "run-a").mkdir(parents=True)
    (runs / "run-a" / "run-record.jsonl").write_text("{}", encoding="utf-8")
    (runs / "empty-dir").mkdir(parents=True)  # 无证据链，应被过滤
    assert app._list_runs(runs) == ["run-b", "run-a"]


def test_requirements_engine_integration(tmp_path):
    """端到端：mock 模式下论证引擎产出 DesignSpecification。"""
    from se_agent.core.schemas import RunConfig
    from se_agent.pipeline.requirements_engine import RequirementsEngine

    engine = RequirementsEngine(str(tmp_path), config=RunConfig(mode="mock"))
    outcome = engine.run("做一个校园学习助手")
    assert outcome["status"] == "completed"
    spec = outcome["spec"]
    assert spec is not None
    payload = spec.model_dump(mode="json")
    # DesignSpecification 顶层含 title / requirements / modules，
    # spec_id 只在经 parse_design_spec 包装后出现。
    assert payload.get("title")
    assert payload.get("requirements")


def test_pipeline_writes_record_for_ledger(tmp_path):
    """端到端流水线在 mock 下跑通 requirements 阶段，留下可回放的证据。"""
    pipeline = Pipeline("run-ledger", stages=default_stages(), data_dir=str(tmp_path))
    pipeline.run(idea="做一个校园学习助手")
    # 未提供 plan/target 时，orchestration/delivery 会如实阻塞；
    # requirements 阶段应已成功并留下证据。
    from se_agent.pipeline.record import RunRecord

    record = RunRecord("run-ledger", str(tmp_path))
    summary = record.summary()
    assert "requirements" in summary["stages"]
    assert summary["stages"]["requirements"]["failed"] == 0
    assert record.verify()["ok"] is True
