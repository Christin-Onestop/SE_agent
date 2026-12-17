"""任务编排层：从设计规格生成任务计划，按依赖执行并留下可核验的证据。

模块分工：
- ``plan``：任务计划结构、依赖、覆盖与产物路径校验。
- ``quality``：LangGraph 驱动的分解 → 审核 → 修订循环。
- ``agent`` / ``agent_executor``：模型调用与执行证据（原始响应、文件、SHA-256）。
- ``engine``：基于 SQLite 事务与 CAS 的任务状态机。
- ``contracts`` / ``handoff``：规格导入、交接包导出与离线校验。
- ``cli`` / ``spec_ui`` / ``dashboard``：命令行、规格审批页、执行看板。
"""

from .engine import Orchestrator, TaskRecord, TaskStatus
from .plan import PlanError, load_plan, validate_plan

__all__ = [
    "Orchestrator",
    "PlanError",
    "TaskRecord",
    "TaskStatus",
    "load_plan",
    "validate_plan",
]
