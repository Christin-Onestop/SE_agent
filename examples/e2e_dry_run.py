"""T4.2 端到端预演脚本骨架：规格 → 计划 → 生成代码 → 跑测试 → 出清单 → 验收。

这是一份**骨架 + 离线预演**，不是最终的真实模型端到端。它把整条链路的各环节
用可注入的函数串起来，证明"规格到可验收交付物"的逻辑闭环成立；等 B 冻结任务
计划、真实模型 API key 到位后，只需替换 ``patch_fn``（模型补丁函数）与
``test_command``（真实测试命令）两处，即可升级为真实端到端（T4.2）。

演示闭环（全部离线可复现）：

1. 准备一个**故意缺文件**的初始工作目录（模拟"待编码的项目"）；
2. 注入一份**自定位测试**（模拟"冻结的 test.md → 测试代码"，用相对自身路径
   定位被测代码，而不是硬编码参考实现路径）；
3. ``tool_loop``：读代码 → 补丁 → 跑测试 → 校验，直到测试通过（T5.1 工具循环）；
4. ``build_manifest``：对生成目录逐文件算哈希、出清单（T2.3）；
5. ``verify_manifest``：复验清单，等价于干净目录复验的最小闭环（T3.2）。

设计约定（与项目分层一致）：

- **规则与模型分离**：脚本只负责编排与记录，不直接调用 OpenAI；补丁由
  ``patch_fn`` 注入，离线用内置 mock，真实时换成 ``ModelRunner`` /
  ``orchestration.agent.request_json`` 包装。
- **诚实记录**：每步耗时、token（mock 标记 ``simulated``）、产物哈希都如实写入
  运行记录 JSON，不伪造任何"通过"。
- **可离线复现**：默认不读环境密钥、不发网络请求，一条命令即可完整跑通。

运行：:

    uv run python examples/e2e_dry_run.py [--output-dir <目录>] [--json]

输出目录默认为 ``examples/_e2e_out/``，内含生成的参考项目、``manifest.json`` 与
``run_record.json``（运行记录）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Callable

# 交付层（只依赖标准库 + 自身规则，不依赖编排层）
from se_agent.delivery.coder import tool_loop
from se_agent.delivery.manifest import build_manifest, verify_manifest

# 参考项目（代码生成的"金标准靶子"）
REFERENCE_ROOT = Path(__file__).resolve().parent / "deliverables" / "campus-study"

# 默认输出目录
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "_e2e_out"

# 模型补丁函数类型：入参为提示词，返回 {"files": {相对路径: 文本}, "summary": str}
PATCH_FN = Callable[[str], dict[str, Any]]


# --------------------------------------------------------------------------- #
# 一、自定位测试文件（模拟"冻结的 test.md → 测试代码"）
# --------------------------------------------------------------------------- #
# 这段测试代码会被写入工作目录，用 `Path(__file__).parent` 定位同目录的被测代码，
# 从而对"生成目录自身"运行，而不是硬编码 examples/deliverables/... 的固定路径。
_SELF_TEST_TEMPLATE = '''"""端到端自定位测试（由 e2e_dry_run 注入，模拟冻结的 test.md）。

对同目录下生成的交付项目做最小验收：数据假设、只读、接口行为、路径穿越。
"""

from __future__ import annotations

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

DELIV = Path(__file__).resolve().parent
STATIC = DELIV / "static"

REQUIRED_FIELDS = ["id", "name", "building", "hours", "source", "updated_at"]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, DELIV / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_data_module_satisfies_assumptions():
    data = _load("data")
    spaces = data.list_spaces()
    assert len(data.list_buildings()) >= 3
    assert len(data.list_hours()) >= 4
    assert len(spaces) >= 8
    ids = [item["id"] for item in spaces]
    assert len(ids) == len(set(ids))
    for item in spaces:
        assert set(item) == set(REQUIRED_FIELDS)
        assert all(item[field] for field in REQUIRED_FIELDS)


def test_data_is_read_only_shallow_copy():
    data = _load("data")
    first = data.list_spaces()
    first[0]["name"] = "被篡改"
    assert data.list_spaces()[0]["name"] != "被篡改"


def test_static_files_exist():
    for name in ("index.html", "app.js", "style.css"):
        assert (STATIC / name).is_file()
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "来源" in html and "更新时间" in html


@pytest.fixture()
def running_server():
    server_mod = _load("server")
    server = server_mod.make_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_api_spaces_returns_200_and_nonempty_json(running_server):
    _, port = running_server
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/spaces", timeout=10) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    assert resp.status == 200
    assert isinstance(payload, list) and payload
    for item in payload:
        assert set(item) == set(REQUIRED_FIELDS)


def test_api_blocks_path_traversal(running_server):
    _, port = running_server
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/../data.py", timeout=10)
    assert exc_info.value.code == 404
'''


# --------------------------------------------------------------------------- #
# 二、离线 mock 补丁函数（骨架默认使用；真实端到端时替换为模型调用）
# --------------------------------------------------------------------------- #
def _mock_patch(prompt: str) -> dict[str, Any]:
    """离线补丁：从参考实现目录读取文件内容，模拟"模型按提示词生成代码"。

    这里不做真实推理，只是把参考实现当作"模型生成的结果"回填，用于证明工具循环的
    调度、补丁校验、测试判定与清单生成整条链路可离线跑通。

    真实端到端时，替换为对 ``ModelRunner.run(phase="project_patch", ...)`` 或
    ``orchestration.agent.request_json(...)`` 的包装即可。
    """
    files: dict[str, str] = {}
    for entry in sorted(REFERENCE_ROOT.rglob("*")):
        if not entry.is_file() or entry.name == "manifest.json":
            continue
        files[entry.relative_to(REFERENCE_ROOT).as_posix()] = entry.read_text(encoding="utf-8")
    return {"files": files, "summary": "离线预演：回填参考实现作为补丁"}


def _default_test_command() -> list[str]:
    """返回离线可跑的测试命令：跑注入到工作目录的 ``test_delivery.py``。

    真实端到端时，这里替换为对"模型生成目录"自身测试的命令，例如
    ``[sys.executable, "-m", "pytest", "tests/", "-q"]``。
    """
    return [sys.executable, "-m", "pytest", "test_delivery.py", "-q"]


# --------------------------------------------------------------------------- #
# 三、运行记录：每步耗时 / token / 产物哈希
# --------------------------------------------------------------------------- #
class _StepRecord:
    """单步运行记录，诚实记录耗时与产物哈希。"""

    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []

    def add(self, name: str, elapsed: float, **fields: Any) -> None:
        self.steps.append({"step": name, "elapsed_s": round(elapsed, 3), **fields})

    def to_dict(self) -> dict[str, Any]:
        return {"steps": self.steps}


# --------------------------------------------------------------------------- #
# 四、主流程
# --------------------------------------------------------------------------- #
def run_e2e(
    output_dir: Path,
    *,
    patch_fn: PATCH_FN | None = None,
    test_command: list[str] | None = None,
) -> dict[str, Any]:
    """执行整条端到端链路，返回运行记录字典。

    链路：准备缺文件的工作目录 → 注入自定位测试 → 工具循环生成代码 → 跑测试 →
    出清单 → 复验清单。
    """
    patch_fn = patch_fn or _mock_patch
    test_command = test_command or _default_test_command()
    # 默认（未显式传入 patch_fn）即离线 mock；显式传入真实模型补丁函数时 token 才可统计。
    using_mock = patch_fn is _mock_patch
    record = _StepRecord()

    # 0) 准备干净的工作目录：只保留 static/（前端骨架），故意去掉 data.py / server.py，
    #    使初始测试失败，从而让 tool_loop 走"补丁 → 通过"的真实循环。
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)
    work = output_dir / "campus-study"
    shutil.copytree(REFERENCE_ROOT, work)
    for missing in ("data.py", "server.py"):
        (work / missing).unlink(missing_ok=True)
    (work / "manifest.json").unlink(missing_ok=True)

    # 注入自定位测试（模拟"冻结的 test.md → 测试代码"这一步）
    (work / "test_delivery.py").write_text(_SELF_TEST_TEMPLATE, encoding="utf-8")

    started = time.monotonic()
    record.add("prepare_workspace", time.monotonic() - started, work=str(work))

    # 1) 工具循环：读代码 → 补丁 → 跑测试 → 校验
    started = time.monotonic()
    loop_result = tool_loop(
        work,
        patch_fn,
        test_command,
        initial_prompt=(
            "依据样例规格 examples/specs/campus-study-design.json 的 3 模块 / 2 接口 / "
            "6 条验收条件，生成并修正交付项目代码，使测试通过。"
        ),
        max_iterations=5,
    )
    record.add(
        "tool_loop",
        time.monotonic() - started,
        passed=loop_result["passed"],
        iterations=loop_result["iterations"],
        patched_files=loop_result["patched_files"],
        reason=loop_result["reason"],
        # mock 补丁不发真实请求，token 记为模拟值；真实端到端时替换为 usage 统计。
        usage={"total_tokens": None, "simulated": using_mock},
    )

    # 2) 生成交付物清单（清单会排除自身 manifest.json，注入的测试文件会一并纳入）
    started = time.monotonic()
    manifest = build_manifest(work, produced_by="e2e_dry_run")
    record.add(
        "build_manifest",
        time.monotonic() - started,
        file_count=len(manifest["files"]),
        root_hash=manifest["root_hash"],
    )

    # 3) 复验清单（对应 D 的干净目录复验 T3.2 的最小闭环）
    started = time.monotonic()
    verify_manifest(work)
    record.add("verify_manifest", time.monotonic() - started, verified=True)

    # 4) 落盘运行记录
    record_path = output_dir / "run_record.json"
    record_path.write_text(
        json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return record.to_dict()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T4.2 端到端预演脚本骨架")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="输出目录（默认 examples/_e2e_out/）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以单行 JSON 输出运行记录（便于脚本间传递）",
    )
    args = parser.parse_args(argv)

    record = run_e2e(args.output_dir)
    if args.json:
        print(json.dumps(record, ensure_ascii=False))
        return 0

    print("T4.2 端到端预演完成：")
    for step in record["steps"]:
        extra = {k: v for k, v in step.items() if k not in {"step", "elapsed_s"}}
        print(f"  - {step['step']}: {step['elapsed_s']}s {extra}")
    print(f"\n运行记录已写入 {args.output_dir / 'run_record.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
