"""交付层工具循环（T5.1）离线测试：用可注入的模型函数与可控测试命令验证循环调度。

不调用真实 API；“测试命令”用 ``sys.executable`` 跑一段可控的 Python 断言，
模拟“测试失败 → 补丁 → 测试通过/失败/达到上限”等分支。
"""

from __future__ import annotations

import sys

import pytest

from se_agent.delivery.coder import CoderError, apply_patch, run_test, tool_loop


def _test_cmd(expr: str) -> list[str]:
    return [sys.executable, "-c", expr]


def test_apply_patch_writes_files_and_rejects_traversal(tmp_path):
    written = apply_patch(tmp_path, {"a.py": "print(1)\n", "sub/b.py": "print(2)\n"})
    assert written == ["a.py", "sub/b.py"]
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "print(1)\n"
    assert (tmp_path / "sub" / "b.py").read_text(encoding="utf-8") == "print(2)\n"
    with pytest.raises(CoderError, match="越界"):
        apply_patch(tmp_path, {"../escape.py": "print(3)\n"})
    with pytest.raises(CoderError, match="非法分隔符"):
        apply_patch(tmp_path, {"C:\\abs.py": "print(3)\n"})


def test_run_test_reports_pass_and_fail(tmp_path):
    passed, output = run_test(_test_cmd("print('ok')"), cwd=tmp_path)
    assert passed is True
    assert "ok" in output
    passed, output = run_test(_test_cmd("import sys; print('boom'); sys.exit(1)"), cwd=tmp_path)
    assert passed is False
    assert "boom" in output


def test_tool_loop_passes_when_initial_test_green(tmp_path):
    result = tool_loop(
        tmp_path,
        patch_fn=lambda prompt: (_ for _ in ()).throw(AssertionError("不应调用")),
        test_command=_test_cmd("pass"),
        initial_prompt="任务",
    )
    assert result["passed"] is True
    assert result["iterations"] == 0
    assert result["patched_files"] == []


def test_tool_loop_converges_with_one_patch(tmp_path):
    # 首测失败（文件不存在）→ 模型补上文件 → 复测通过。
    state = {"calls": 0}

    def patch_fn(prompt: str) -> dict:
        state["calls"] += 1
        assert "上次测试失败输出" in prompt  # 失败输出应回传给模型
        return {"files": {"flag.txt": "ok"}, "summary": "补上文件"}

    result = tool_loop(
        tmp_path,
        patch_fn=patch_fn,
        test_command=_test_cmd(
            "from pathlib import Path; assert Path('flag.txt').read_text() == 'ok'"
        ),
        initial_prompt="创建 flag.txt",
    )
    assert result["passed"] is True
    assert result["iterations"] == 1
    assert result["patched_files"] == ["flag.txt"]
    assert state["calls"] == 1


def test_tool_loop_stops_at_max_iterations(tmp_path):
    result = tool_loop(
        tmp_path,
        patch_fn=lambda prompt: {"files": {"never.txt": "x"}, "summary": "永远不对"},
        test_command=_test_cmd("import sys; sys.exit(1)"),
        initial_prompt="无法通过",
        max_iterations=3,
    )
    assert result["passed"] is False
    assert result["iterations"] == 3
    assert "达到最大循环次数" in result["reason"]


def test_tool_loop_rejects_illegal_patch(tmp_path):
    result = tool_loop(
        tmp_path,
        patch_fn=lambda prompt: {"files": {"../escape.py": "x"}, "summary": "越界"},
        test_command=_test_cmd("import sys; sys.exit(1)"),
        initial_prompt="越界补丁",
    )
    assert result["passed"] is False
    assert "越界" in result["reason"]


def test_tool_loop_reports_model_failure(tmp_path):
    def boom(prompt: str) -> dict:
        raise RuntimeError("模型挂了")

    result = tool_loop(
        tmp_path,
        patch_fn=boom,
        test_command=_test_cmd("import sys; sys.exit(1)"),
        initial_prompt="任务",
    )
    assert result["passed"] is False
    assert "补丁生成失败" in result["reason"]
    assert "模型挂了" in result["reason"]
