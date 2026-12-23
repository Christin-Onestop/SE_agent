"""阶段与门禁：定义流水线的阶段序列，以及每个阶段结束后的放行判定。

一个 ``Stage`` 描述一段端到端流程，包含：

- ``name``：阶段唯一名（requirements / orchestration / delivery）。
- ``deps``：前置阶段，用于保证顺序。
- ``run``：桥接函数，签名 ``(context) -> dict``，返回该阶段的产物与校验结论。
- ``gate``：门禁函数，签名 ``(context, result) -> GateResult``，
  返回是否放行进入下一阶段，以及不放行的原因。

门禁的核心原则（借 Harnessless）：
**任何校验结论都写入证据链，门禁不通过时整条流水线停在该阶段，
绝不静默跳过或「口头总结」掩盖失败。**
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class PipelineError(RuntimeError):
    """流水线执行错误（阶段失败或门禁不放行）。"""


@dataclass
class GateResult:
    """门禁判定结果。"""

    passed: bool
    reason: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)

    @staticmethod
    def ok(reason: str = "", checks: list[dict[str, Any]] | None = None) -> "GateResult":
        return GateResult(True, reason, checks or [])

    @staticmethod
    def blocked(reason: str, checks: list[dict[str, Any]] | None = None) -> "GateResult":
        return GateResult(False, reason, checks or [])


@dataclass
class Stage:
    """流水线中的一个阶段。"""

    name: str
    run: Callable[[dict[str, Any]], dict[str, Any]]
    gate: Callable[[dict[str, Any], dict[str, Any]], GateResult]
    deps: list[str] = field(default_factory=list)
    description: str = ""

    def can_run(self, completed: set[str]) -> bool:
        return all(dep in completed for dep in self.deps)


class StageGate:
    """阶段门禁的容器与判定入口。"""

    def __init__(self, stages: list[Stage]):
        self._by_name = {s.name: s for s in stages}
        self.stages = stages

    def names(self) -> list[str]:
        return [s.name for s in self.stages]

    def get(self, name: str) -> Stage:
        try:
            return self._by_name[name]
        except KeyError as exc:
            raise PipelineError(f"未知阶段：{name}") from exc

    def validate(self) -> None:
        """校验阶段定义：名字唯一、依赖存在且无环。"""
        names = self.names()
        if len(names) != len(set(names)):
            raise PipelineError("阶段名重复")
        for s in self.stages:
            for dep in s.deps:
                if dep not in names:
                    raise PipelineError(f"阶段 {s.name} 依赖了未知阶段 {dep}")
        # 拓扑序检测环
        resolved: set[str] = set()
        pending = list(self.stages)
        while pending:
            progressed = False
            rest = []
            for s in pending:
                if all(d in resolved for d in s.deps):
                    resolved.add(s.name)
                    progressed = True
                else:
                    rest.append(s)
            if not progressed:
                raise PipelineError(
                    "阶段依赖存在环：" + ", ".join(s.name for s in rest)
                )
            pending = rest

    def execution_order(self) -> list[Stage]:
        """按依赖拓扑排序返回执行顺序。"""
        self.validate()
        resolved: list[Stage] = []
        remaining = list(self.stages)
        while remaining:
            for s in list(remaining):
                if all(d in {x.name for x in resolved} for d in s.deps):
                    resolved.append(s)
                    remaining.remove(s)
                    break
            else:
                raise PipelineError("阶段依赖无法拓扑排序")
        return resolved
