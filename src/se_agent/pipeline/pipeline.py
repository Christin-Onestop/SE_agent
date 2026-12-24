"""Pipeline 主体：调度阶段、执行门禁、支持断点续跑与证据回放。

用法概览：:

    from se_agent.pipeline import Pipeline
    from se_agent.pipeline.stages import default_stages

    p = Pipeline("run-001", stages=default_stages(), data_dir="data")
    state = p.run(idea="做一个校园学习助手")

    # 断点续跑（跳过已成功阶段，从失败/未完成处继续）
    state = p.resume()

设计要点：

- 每个阶段执行前写 ``started``，执行后写 ``ok``/``failed`` 证据。
- 门禁不通过即抛 ``PipelineError``，但已写证据仍保留，供回放定位。
- ``resume`` 依据证据链里每阶段最后一次 ``ok`` 判断哪些阶段已完成，
  从第一个未完成阶段继续，绝不重复执行已成功的阶段。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .gates import PipelineError, Stage, StageGate
from .record import RunRecord


@dataclass
class PipelineState:
    """一次运行结束后的状态快照。"""

    run_id: str
    stages_completed: list[str] = field(default_factory=list)
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed_stage: str | None = None
    failure_reason: str | None = None

    @property
    def finished(self) -> bool:
        return self.failed_stage is None

    @property
    def last_stage(self) -> str | None:
        return self.stages_completed[-1] if self.stages_completed else None


class Pipeline:
    """端到端编排器。"""

    def __init__(
        self,
        run_id: str,
        *,
        stages: list[Stage] | None = None,
        data_dir: str | Path = "data",
    ):
        if not run_id.strip():
            raise PipelineError("缺少运行编号")
        self.run_id = run_id
        self.data_dir = Path(data_dir)
        self.record = RunRecord(run_id, data_dir)
        self.gate = StageGate(stages or [])
        self.gate.validate()

    # -- 上下文与状态 -----------------------------------------------------

    def _context(self, **extra: Any) -> dict[str, Any]:
        ctx: dict[str, Any] = {
            "run_id": self.run_id,
            "data_dir": self.data_dir,
            "record": self.record,
            "completed": set(),
            "results": {},
        }
        ctx.update(extra)
        return ctx

    def completed_stages(self) -> set[str]:
        """依据证据链判断已成功完成的阶段（每阶段最后一次记录为 ok）。"""
        completed: set[str] = set()
        last_by_stage: dict[str, str] = {}
        for step in self.record.steps():
            last_by_stage[step.stage] = step.status
        for stage, status in last_by_stage.items():
            if status == "ok":
                completed.add(stage)
        return completed

    def recorded_inputs(self) -> dict[str, Any]:
        """扫描证据链里所有 ``start`` 记录，按出现顺序合并输入快照。

        用于 ``resume`` 自动恢复上一次运行用的输入（idea/spec_path/plan_path/
        target_dir/package_dir 等），后出现的同名键覆盖先出现的。
        """
        merged: dict[str, Any] = {}
        for step in self.record.steps():
            if step.action == "start" and step.input:
                merged.update(step.input)
        return merged

    def completed_results(self) -> dict[str, dict[str, Any]]:
        """对每个已完成阶段，取它最后一条 ``run ok`` 记录的 output 作为结果。

        输出即完整 result（含 summary/spec/plan/manifest/acceptance 等），
        供 resume 恢复上下文，避免重复执行已完成阶段却拿不到上游产物。
        """
        results: dict[str, dict[str, Any]] = {}
        for step in self.record.steps():
            if step.action == "run" and step.status == "ok" and step.output:
                results[step.stage] = step.output
        return results

    # -- 执行 -------------------------------------------------------------

    def run(self, **inputs: Any) -> PipelineState:
        """从头执行流水线（已有成功阶段的会自动跳过，等价于 resume）。"""
        completed = self.completed_stages()
        context = self._context(**inputs)
        context["completed"] = completed
        return self._advance(context, completed)

    def resume(self, **inputs: Any) -> PipelineState:
        """从断点续跑：自动恢复上次输入，允许调用方覆盖或补新输入。

        恢复顺序：``recorded_inputs()`` 作为基底，``inputs`` 覆盖其上——
        例如上次缺 ``plan_path`` 失败，这次 ``resume(plan_path=...)`` 补上续跑。
        已完成阶段的产物从证据链重建（``completed_results()``），不重复执行。
        """
        merged = {**self.recorded_inputs(), **inputs}
        completed = self.completed_stages()
        context = self._context(**merged)
        context["completed"] = completed
        context["results"].update(self.completed_results())
        return self._advance(context, completed)

    def _advance(self, context: dict[str, Any], completed: set[str]) -> PipelineState:
        results: dict[str, dict[str, Any]] = context["results"]
        failed_stage: str | None = None
        failure_reason: str | None = None

        for stage in self.gate.execution_order():
            if stage.name in completed:
                continue
            try:
                result = self._run_stage(stage, context)
                results[stage.name] = result
                completed.add(stage.name)
            except PipelineError as exc:
                failed_stage = stage.name
                failure_reason = str(exc)
                break

        return PipelineState(
            run_id=self.run_id,
            stages_completed=[s.name for s in self.gate.execution_order() if s.name in completed],
            results=results,
            failed_stage=failed_stage,
            failure_reason=failure_reason,
        )

    def _run_stage(self, stage: Stage, context: dict[str, Any]) -> dict[str, Any]:
        self.record.record(stage.name, "start", "started", input=self._stage_inputs(context))
        try:
            result = stage.run(context)
        except Exception as exc:  # noqa: BLE001 —— 任何异常都要留痕为失败
            self.record.record(
                stage.name, "run", "failed", reason=str(exc),
            )
            raise PipelineError(f"阶段 {stage.name} 执行失败：{exc}") from exc

        self.record.record(
            stage.name,
            "run",
            "ok",
            output=self._serializable_result(result),
            checks=result.get("checks"),
        )

        gate_result = stage.gate(context, result)
        checks = gate_result.checks or []
        self.record.record(
            stage.name,
            "gate",
            "ok" if gate_result.passed else "failed",
            reason=gate_result.reason,
            checks=checks,
        )
        if not gate_result.passed:
            raise PipelineError(
                f"阶段 {stage.name} 门禁不通过：{gate_result.reason or '未提供原因'}"
            )
        return result

    @staticmethod
    def _stage_inputs(context: dict[str, Any]) -> dict[str, Any]:
        """抽取写入证据的输入摘要，避免把不可序列化对象写进 JSONL。"""
        safe: dict[str, Any] = {}
        for key, value in context.items():
            if key in {"record", "completed", "results", "data_dir"}:
                continue
            try:
                # 只保留可 JSON 序列化的标量/结构，复杂对象只记类型名。
                if isinstance(value, (str, int, float, bool, type(None))):
                    safe[key] = value
                elif isinstance(value, (dict, list, tuple)):
                    safe[key] = value
                else:
                    safe[key] = f"<{type(value).__name__}>"
            except Exception:  # noqa: BLE001
                safe[key] = f"<{type(value).__name__}>"
        return safe

    @staticmethod
    def _serializable_result(result: dict[str, Any]) -> dict[str, Any]:
        """把阶段返回的完整 result 转成可 JSON 序列化结构（供证据链持久化）。

        去掉不可序列化对象（换成类型名占位），保证后续 resume 能从 JSONL 恢复。
        """
        import json

        def _norm(value: Any) -> Any:
            if isinstance(value, (str, int, float, bool, type(None))):
                return value
            if isinstance(value, dict):
                return {k: _norm(v) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [_norm(v) for v in value]
            try:
                json.dumps(value)
                return value
            except (TypeError, ValueError):
                return f"<{type(value).__name__}>"

        return _norm(result)
