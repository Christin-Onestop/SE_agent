"""流程编排层：三主线串一条带人工检查门禁的线性流水线。

对外暴露：
- ``FlowStore``：SQLite 持久化（流程/阶段/产物/检查记录）。
- ``FlowEngine``：状态机（推进、批准、编辑、驳回）。
- ``stages``：三线桥接（需求论证 / 任务编排 / 交付验收的产物契约）。
"""

from .flow_engine import FlowEngine
from .flow_store import FlowError, FlowStore

__all__ = ["FlowEngine", "FlowError", "FlowStore"]
