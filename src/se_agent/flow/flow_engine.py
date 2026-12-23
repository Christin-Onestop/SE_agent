"""流程引擎：驱动「三主线串一条」的线性状态机，带人工检查门禁。

状态机：

    requirements ──(批准)──► orchestration ──(批准)──► delivery ──(批准)──► done

每个阶段的推进：

1. ``advance``：执行当前阶段，产出 artifact，状态置 ``awaiting_review``。
2. 人工检查（三种动作）：
   - ``approve``：校验产物 → 批准 → 进入下一阶段（或整体完成）。
   - ``edit``：用检查人提交的新产物覆盖 → 重新校验 → 若通过则等同批准进入下一阶段。
   - ``reject``：记录理由 → 本阶段回到可重跑（run_count 递增），产物保留供参考。

所有动作都写进检查记录（reviews），不丢历史、不改写已批准结论。
"""

from __future__ import annotations

from typing import Any

from se_agent.flow import stages as stage_impl
from se_agent.flow.flow_store import (
    FLOW_DONE,
    STAGE_APPROVED,
    STAGE_AWAITING,
    STAGE_FAILED,
    STAGE_PENDING,
    STAGE_RUNNING,
    STAGES,
    FlowError,
    FlowStore,
)

# 每阶段：执行函数、校验函数。
_STAGE_IMPL = {
    "requirements": (stage_impl.run_requirements, stage_impl.validate_requirements_artifact),
    "orchestration": (stage_impl.run_orchestration, stage_impl.validate_orchestration_artifact),
    "delivery": (stage_impl.run_delivery, stage_impl.validate_delivery_artifact),
}


class FlowEngine:
    """三主线一条龙的编排引擎。"""

    def __init__(
        self,
        store: FlowStore,
        *,
        data_dir: str = "data",
        mode: str = "deepseek",
    ):
        self.store = store
        self.data_dir = data_dir
        self.mode = mode

    # -- 查询 -------------------------------------------------------------

    def status(self, flow_id: str) -> dict[str, Any]:
        """返回流程完整状态快照，供前端渲染。"""
        flow = self.store.get_flow(flow_id)
        stages = {s: self.store.get_stage(flow_id, s) for s in STAGES}
        return {
            "flow": flow,
            "stages": stages,
            "reviews": self.store.list_reviews(flow_id),
        }

    # -- 执行 -------------------------------------------------------------

    def advance(self, flow_id: str) -> dict[str, Any]:
        """执行当前阶段，产出 artifact 并停在人工检查门禁。

        前置：当前阶段必须处于 pending 或 failed（未批准）状态。
        """
        flow = self.store.get_flow(flow_id)
        if flow["status"] == FLOW_DONE:
            raise FlowError("流程已完成，无需推进")
        stage = flow["current_stage"]
        current = self.store.get_stage(flow_id, stage)
        if current and current["status"] in {STAGE_AWAITING, STAGE_APPROVED}:
            raise FlowError(f"阶段 {stage} 已产出/已批准，请先完成检查")

        self.store.set_stage_status(flow_id, stage, STAGE_RUNNING, bump_run=True)

        try:
            result = self._run_stage(stage, flow, flow_id)
        except Exception as exc:  # noqa: BLE001 —— 任何失败都留痕
            self.store.set_stage_status(flow_id, stage, STAGE_FAILED, error=str(exc))
            raise FlowError(f"阶段 {stage} 执行失败：{exc}") from exc

        self.store.set_stage_status(
            flow_id, stage, STAGE_AWAITING,
            artifact=result["artifact"], artifact_kind=result.get("kind"),
        )
        return self.status(flow_id)

    def _run_stage(self, stage: str, flow: dict[str, Any], flow_id: str) -> dict[str, Any]:
        if stage == "requirements":
            return stage_impl.run_requirements(flow["idea"], data_dir=self.data_dir, mode=self.mode)

        if stage == "orchestration":
            spec = self._required_artifact(flow_id, "requirements")
            return stage_impl.run_orchestration(spec, mode=self.mode)

        if stage == "delivery":
            spec = self._required_artifact(flow_id, "requirements")
            plan = self._required_artifact(flow_id, "orchestration")
            target = flow.get("target_dir") or None
            return stage_impl.run_delivery(spec, plan, target_dir=target)

        raise FlowError(f"未知阶段：{stage}")

    def _required_artifact(self, flow_id: str, stage: str) -> dict[str, Any]:
        data = self.store.get_stage(flow_id, stage)
        if not data or data["status"] != STAGE_APPROVED or not data.get("artifact"):
            raise FlowError(f"阶段 {stage} 尚未批准，无法作为下一阶段的输入")
        return data["artifact"]

    # -- 人工检查 ---------------------------------------------------------

    def approve(self, flow_id: str, *, reviewer: str = "", comment: str = "") -> dict[str, Any]:
        """批准当前阶段产物，进入下一阶段（或完成）。"""
        flow = self.store.get_flow(flow_id)
        stage = flow["current_stage"]
        current = self.store.get_stage(flow_id, stage)
        self._require_reviewable(current, stage)

        artifact = current["artifact"]
        self._validate(stage, artifact)

        # 记录检查
        self.store.add_review(
            flow_id, stage, "approve",
            comment=comment, artifact_before=artifact, reviewer=reviewer,
        )
        self.store.set_stage_status(flow_id, stage, STAGE_APPROVED, artifact=artifact)

        return self._advance_after_approval(flow_id, stage)

    def edit(
        self,
        flow_id: str,
        artifact: dict[str, Any],
        *,
        reviewer: str = "",
        comment: str = "",
    ) -> dict[str, Any]:
        """检查人编辑产物：覆盖原产物、重新校验，通过则等同批准进入下一阶段。"""
        flow = self.store.get_flow(flow_id)
        stage = flow["current_stage"]
        current = self.store.get_stage(flow_id, stage)
        self._require_reviewable(current, stage)

        before = current["artifact"]
        self._validate(stage, artifact)

        self.store.add_review(
            flow_id, stage, "edit",
            comment=comment, artifact_before=before, artifact_after=artifact, reviewer=reviewer,
        )
        self.store.set_stage_status(flow_id, stage, STAGE_APPROVED, artifact=artifact)

        return self._advance_after_approval(flow_id, stage)

    def reject(self, flow_id: str, *, reviewer: str = "", comment: str = "") -> dict[str, Any]:
        """驳回当前产物：记录理由，阶段回到可重跑状态。"""
        flow = self.store.get_flow(flow_id)
        stage = flow["current_stage"]
        current = self.store.get_stage(flow_id, stage)
        self._require_reviewable(current, stage)

        if not comment.strip():
            raise FlowError("驳回必须附理由")
        self.store.add_review(
            flow_id, stage, "reject",
            comment=comment, artifact_before=current["artifact"], reviewer=reviewer,
        )
        # 回到 pending，允许再次 advance 重跑。
        self.store.set_stage_status(flow_id, stage, STAGE_PENDING)
        return self.status(flow_id)

    # -- 内部工具 ---------------------------------------------------------

    def _require_reviewable(self, current: dict[str, Any] | None, stage: str) -> None:
        if not current or current["status"] != STAGE_AWAITING:
            raise FlowError(f"阶段 {stage} 不在待检查状态，无法执行人工检查")
        if not current.get("artifact"):
            raise FlowError(f"阶段 {stage} 缺少产物，无法检查")

    def _validate(self, stage: str, artifact: dict[str, Any]) -> None:
        _, validator = _STAGE_IMPL[stage]
        validator(artifact)

    def _advance_after_approval(self, flow_id: str, stage: str) -> dict[str, Any]:
        idx = STAGES.index(stage)
        if idx + 1 < len(STAGES):
            nxt = STAGES[idx + 1]
            # set_stage_status 会把 current_stage 更新为 nxt。
            self.store.set_stage_status(flow_id, nxt, STAGE_PENDING)
        else:
            self.store.set_flow_done(flow_id)
        return self.status(flow_id)
