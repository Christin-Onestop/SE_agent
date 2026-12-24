"""项目 .env 加载测试：保证任意入口都能读到项目配置。"""

from __future__ import annotations

import os

from se_agent.core.models import configured_model, load_project_env


def test_load_project_env_from_cwd(tmp_path, monkeypatch) -> None:
    """从当前工作目录加载 .env，且 configured_model 能据此选择真实模型。"""
    (tmp_path / ".env").write_text(
        "DEEPSEEK_API_KEY=test-key-only\nDEEPSEEK_MODEL=deepseek-flash\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for name in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "MODEL_API_KEY", "MODEL_BASE_URL", "MODEL_NAME"):
        monkeypatch.delenv(name, raising=False)

    load_project_env()

    assert os.environ.get("DEEPSEEK_API_KEY") == "test-key-only"
    cfg = configured_model()
    assert cfg.mode == "deepseek"
    assert cfg.model == "deepseek-flash"


def test_load_project_env_does_not_override_explicit_env(tmp_path, monkeypatch) -> None:
    """显式注入的环境变量优先于 .env，便于部署和离线演示覆盖。"""
    (tmp_path / ".env").write_text("DEEPSEEK_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")

    load_project_env()

    assert os.environ.get("DEEPSEEK_API_KEY") == "from-env"
