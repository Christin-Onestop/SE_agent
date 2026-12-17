"""基础冒烟：包可导入、核心数据结构可序列化、mock 可离线出题。"""

from requirement_helpers import candidates

from se_agent import __version__
from se_agent.core.mock import mock_reply
from se_agent.core.schemas import ROLES, RunConfig


def test_version():
    assert __version__ == "0.1.0"


def test_mock_divergence_is_offline_and_deterministic():
    first = mock_reply("diverge", "pm", {})
    second = mock_reply("diverge", "pm", {})
    assert first == second
    assert first["options"]


def test_cluster_builds_candidates_without_model():
    board = candidates()
    assert board.options
    assert all(option.claim_ids for option in board.options)
    assert all(role in ROLES for role in ("pm", "user", "tech", "devil"))


def test_run_config_roundtrip():
    config = RunConfig(max_calls=4, max_tokens=20_000)
    assert RunConfig.model_validate_json(config.model_dump_json()) == config
