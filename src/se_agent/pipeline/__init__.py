"""整合编排层：把需求生成、任务编排与交付验收串成一条端到端流水线。

设计目标（参考原仓库 ``integration/service.py`` 与 Harnessless 的「证据链可回放」思想）：

- **显式阶段**：``requirements`` → ``orchestration`` → ``delivery`` 三个阶段，
  各自通过桥接函数调用既有层的能力，不重复实现业务规则。
- **诚实证据**：每一步的输入、输出、命令与校验结论都以追加方式写入
  ``run-record.jsonl``，任何门禁不通过都不会被口头总结覆盖。
- **可回放**：流水线支持从任意断点 ``resume``，并重新核对已记录证据的一致性。
- **门禁**：每个阶段结束时由 ``Gate`` 判定能否进入下一阶段，失败即停并留痕。

模块分工：
- ``record``：证据链（RunRecord / RunStep，JSONL 追加 + 摘要 + 回放）。
- ``gates``：阶段门禁与阶段定义。
- ``stages``：三个阶段的桥接实现（调用 requirements / orchestration / delivery）。
- ``pipeline``：Pipeline 主体（调度、门禁、断点续跑）。
- ``cli``：命令行入口。
"""

from .gates import PipelineError, Stage, StageGate
from .pipeline import Pipeline, PipelineState
from .record import RunRecord, RunStep

__all__ = [
    "Pipeline",
    "PipelineError",
    "PipelineState",
    "RunRecord",
    "RunStep",
    "Stage",
    "StageGate",
]
