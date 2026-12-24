"""命令行入口：驱动端到端整合编排流水线。

用法：:

    se-agent-pipeline run --spec examples/specs/campus-study-design.json \
        --plan tests/fixtures/todo-plan.json --target examples/deliverables/campus-study

    se-agent-pipeline run --idea "做一个校园学习助手"   # 仅记录想法，门禁会提示缺规格

    se-agent-pipeline resume --run-id <id> [--plan <path>]   # 从断点续跑，可补缺的输入
    se-agent-pipeline replay --run-id <id>    # 回放证据链并做一致性校验
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .pipeline import Pipeline
from .stages import default_stages


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="se-agent-pipeline", description="整合编排流水线")
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="执行端到端流水线")
    run.add_argument("--run-id", help="运行编号（缺省自动生成）")
    run.add_argument("--idea", help="一句话想法")
    run.add_argument("--spec", help="设计规格 JSON 文件路径")
    run.add_argument("--plan", help="任务计划 JSON 文件路径")
    run.add_argument("--target", dest="target_dir", help="交付目录")
    run.add_argument("--package", dest="package_dir", help="验收包目录（可选）")
    run.add_argument("--data-dir", default="data", help="数据目录")

    resume = sub.add_parser("resume", help="从断点续跑（自动恢复上次输入，可补缺）")
    resume.add_argument("--run-id", required=True)
    resume.add_argument("--idea", help="覆盖/补充想法")
    resume.add_argument("--spec", dest="spec_path", help="覆盖/补充规格路径")
    resume.add_argument("--plan", dest="plan_path", help="覆盖/补充计划路径")
    resume.add_argument("--target", dest="target_dir", help="覆盖/补充交付目录")
    resume.add_argument("--package", dest="package_dir", help="覆盖/补充验收包目录")
    resume.add_argument("--data-dir", default="data")

    replay = sub.add_parser("replay", help="回放证据链并校验一致性")
    replay.add_argument("--run-id", required=True)
    replay.add_argument("--data-dir", default="data")

    return p


def _make_run_id() -> str:
    import time

    return time.strftime("run-%Y%m%d-%H%M%S")


def _cmd_run(args: argparse.Namespace) -> int:
    run_id = args.run_id or _make_run_id()
    pipeline = Pipeline(run_id, stages=default_stages(), data_dir=args.data_dir)
    inputs: dict[str, Any] = {}
    if args.idea:
        inputs["idea"] = args.idea
    if args.spec:
        inputs["spec_path"] = args.spec
    if args.plan:
        inputs["plan_path"] = args.plan
    if args.target_dir:
        inputs["target_dir"] = args.target_dir
    if args.package_dir:
        inputs["package_dir"] = args.package_dir

    state = pipeline.run(**inputs)
    print(json.dumps(_state_payload(state), ensure_ascii=False, indent=2))
    return 0 if state.finished else 1


def _cmd_resume(args: argparse.Namespace) -> int:
    pipeline = Pipeline(args.run_id, stages=default_stages(), data_dir=args.data_dir)
    inputs: dict[str, Any] = {}
    if args.idea:
        inputs["idea"] = args.idea
    if args.spec_path:
        inputs["spec_path"] = args.spec_path
    if args.plan_path:
        inputs["plan_path"] = args.plan_path
    if args.target_dir:
        inputs["target_dir"] = args.target_dir
    if args.package_dir:
        inputs["package_dir"] = args.package_dir
    state = pipeline.resume(**inputs)
    print(json.dumps(_state_payload(state), ensure_ascii=False, indent=2))
    return 0 if state.finished else 1


def _cmd_replay(args: argparse.Namespace) -> int:
    from .record import RunRecord

    record = RunRecord(args.run_id, args.data_dir)
    report = record.verify()
    print(json.dumps({"verify": report, "summary": record.summary()},
                     ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


def _state_payload(state) -> dict[str, Any]:
    return {
        "run_id": state.run_id,
        "finished": state.finished,
        "stages_completed": state.stages_completed,
        "failed_stage": state.failed_stage,
        "failure_reason": state.failure_reason,
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "resume":
        return _cmd_resume(args)
    if args.command == "replay":
        return _cmd_replay(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
