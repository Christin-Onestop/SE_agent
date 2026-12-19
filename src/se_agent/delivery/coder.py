"""工具循环编码（T5.1）：读代码 → 生成补丁 → 应用补丁 → 跑测试 → 校验，循环直至通过。

与项目分层约定一致：

- **规则与模型分离**：本模块的循环调度、补丁路径校验、测试结果判定都是纯规则；
  模型调用通过调用方注入的 ``patch_fn`` 完成，本模块不直接调用 OpenAI。
- **诚实状态**：补丁生成失败、测试失败、达到上限都如实返回，不伪造“通过”。
- **fail-closed**：补丁路径越界、补丁非法一律拒绝，不静默接受。

模型补丁契约（``patch_fn`` 的返回值）为 JSON：:

    {"files": {"相对路径": "完整新文本"}, "summary": "一句话说明改动"}

``files`` 之外的键被忽略；相对路径必须安全（禁止绝对路径、``..``、反斜杠、盘符）。
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

PATCH_FN = Callable[[str], dict[str, Any]]
TEST_FN = Callable[[], tuple[bool, str]]


class CoderError(ValueError):
    """工具循环编码失败。"""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CoderError(message)


def _safe_relative(path: str) -> PurePosixPath:
    """校验补丁路径为安全的相对 POSIX 路径，越界或格式非法即报错。"""
    _require(isinstance(path, str) and bool(path.strip()), f"补丁路径无效：{path!r}")
    _require("\\" not in path and ":" not in path, f"补丁路径含非法分隔符：{path!r}")
    relative = PurePosixPath(path)
    _require(not relative.is_absolute() and ".." not in relative.parts,
             f"补丁路径越界：{path!r}")
    _require(relative.as_posix() == path, f"补丁路径需为规范相对路径：{path!r}")
    return relative


def apply_patch(root: Path, files: dict[str, str]) -> list[str]:
    """把补丁写入工作目录，返回被修改文件的相对路径列表。

    每个路径都要通过安全校验；路径不存在的父目录会创建（但不会写出 ``root`` 之外）。
    """
    _require(root.is_dir(), f"工作目录不存在：{root}")
    _require(isinstance(files, dict) and bool(files), "补丁 files 不能为空")
    root_resolved = root.resolve()
    written: list[str] = []
    for relative, content in files.items():
        _safe_relative(relative)
        _require(isinstance(content, str), f"{relative} 的补丁内容必须是文本")
        target = (root_resolved / relative).resolve()
        if not target.is_relative_to(root_resolved):
            raise CoderError(f"补丁路径越界：{relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(relative)
    return sorted(written)


def run_test(test_command: list[str], *, cwd: Path, timeout: int = 120) -> tuple[bool, str]:
    """在 ``cwd`` 下运行测试命令，返回 ``(通过, 输出文本)``。

    返回码 0 视为通过；非零视为失败并保留输出供模型下次修复参考。
    """
    _require(isinstance(test_command, list) and test_command, "测试命令不能为空")
    try:
        result = subprocess.run(
            test_command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return False, f"测试超时（>{timeout}s）：{exc}"
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip()


def tool_loop(
    root: Path,
    patch_fn: PATCH_FN,
    test_command: list[str],
    *,
    initial_prompt: str,
    max_iterations: int = 5,
    timeout: int = 120,
) -> dict[str, Any]:
    """工具循环：读代码 → 生成补丁 → 应用 → 跑测试，直到通过或达到上限。

    参数：
    - ``root``：工作目录（含代码与测试）。
    - ``patch_fn``：模型补丁函数，入参为提示词（含上下文与上次测试失败），返回补丁 JSON。
    - ``test_command``：测试命令（如 ``["uv", "run", "pytest", "-q"]``）。
    - ``initial_prompt``：首轮提示词（任务描述）。
    - ``max_iterations``：最大循环次数。
    - ``timeout``：单次测试超时秒数。

    返回：``{"passed", "iterations", "patched_files", "last_output", "reason"}``。
    任何失败都如实反映在 ``passed`` 与 ``reason`` 中，不伪造通过。
    """
    _require(root.is_dir(), f"工作目录不存在：{root}")
    _require(max_iterations >= 1, "最大循环次数必须 >= 1")

    passed, output = run_test(test_command, cwd=root, timeout=timeout)
    if passed:
        return {
            "passed": True, "iterations": 0, "patched_files": [],
            "last_output": output, "reason": "初始测试已通过，无需改动",
        }

    prompt = initial_prompt
    patched: list[str] = []
    for iteration in range(1, max_iterations + 1):
        context = prompt
        if output:
            context += f"\n\n上次测试失败输出：\n{output}"
        try:
            patch = patch_fn(context)
        except Exception as exc:  # 模型层错误不外泄内部细节，但保留原因
            return {
                "passed": False, "iterations": iteration, "patched_files": patched,
                "last_output": output, "reason": f"补丁生成失败：{type(exc).__name__}: {exc}",
            }
        _require(isinstance(patch, dict), "补丁必须是 JSON 对象")
        files = patch.get("files")
        _require(isinstance(files, dict) and bool(files), "补丁缺少非空 files 字段")
        try:
            written = apply_patch(root, files)
        except CoderError as exc:
            return {
                "passed": False, "iterations": iteration, "patched_files": patched,
                "last_output": output, "reason": str(exc),
            }
        patched.extend(p for p in written if p not in patched)
        passed, output = run_test(test_command, cwd=root, timeout=timeout)
        if passed:
            return {
                "passed": True, "iterations": iteration, "patched_files": sorted(set(patched)),
                "last_output": output, "reason": "测试通过",
            }

    return {
        "passed": False, "iterations": max_iterations, "patched_files": sorted(set(patched)),
        "last_output": output, "reason": f"达到最大循环次数 {max_iterations}，测试仍未通过",
    }
