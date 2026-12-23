"""需求论证引擎：把一句话想法经多角色论证收敛为设计规格（最小完整闭环）。

这是 pipeline 的 requirements 阶段在「无现成规格」时的驱动引擎。它复用
``requirements`` 层的规则函数与 ``core`` 的 ``Store`` / ``ModelRunner``，
把原仓库 ``integration/workflow.py`` 里 3000+ 行的状态机收敛为一条可离线验证的
主线：

    idea → frame → problem_explore → problem_definition
         → diverge(4 角色) → cluster → synthesize → shortlist
         → critique → respond → score → select → draft → signoff
         → requirements_spec → DesignSpecification

每个节点遵循同一模式：读取黑板 → 调 ``ModelRunner.run``（或规则函数）→
写回黑板 → ``Store.publish`` 落版本。模型调用在 ``mode="mock"`` 时由
``core/mock.py`` 提供固定场景，可离线端到端跑通；真实模型只需配置密钥。

决策策略（``decision_policy``）：当 ``RunConfig.decision_policy=True`` 时，
黑板 ``deliberation.delegated_decisions`` 置位，``select`` 阶段走
``preflight`` 更严判定；存在 P1 级异议或共识不足时调用 ``adjudicate``
裁决收口（产出 ``adjudicate`` 决策并把异议移入已裁决），否则如实停在
``partial``。关闭时走 legacy ``evaluate`` 路径。

诚实边界：引擎在收敛不达标时以 ``ConvergenceResult`` 记录原因并返回
``status="partial"``，不伪造「已收敛」；产出规格前必须通过
``scope_contract.validate_content`` 的校验，任何校验失败都不静默覆盖。
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from se_agent.core.models import ModelRunner
from se_agent.core.planning import DesignSpecification, Engineering
from se_agent.core.schemas import (
    ROLES,
    Blackboard,
    Decision,
    Deliberation,
    Divergence,
    Frame,
    Role,
    RunConfig,
    Signoff,
    digest,
)
from se_agent.core.storage import Store
from se_agent.requirements import decision_policy, phases, traceability
from se_agent.requirements import deliberation as rules
from se_agent.requirements.chat import UNDECIDED
from se_agent.requirements.convergence import DeliberationController, candidate_deliberation
from se_agent.requirements.scope_contract import validate_content
from se_agent.requirements.trade_study import role_scores


class RequirementsError(RuntimeError):
    """需求论证失败（无候选、收敛不达标或规格校验不过）。"""


class _PartialConvergence(Exception):
    """论证停在 partial（裁决门或签署门未通过），用于短路主流程并如实返回状态。"""


class RequirementsEngine:
    """驱动需求论证最小闭环，产出 DesignSpecification。"""

    def __init__(self, data_dir: str | Path = "data", *, config: RunConfig | None = None):
        self.data_dir = Path(data_dir)
        self.store = Store(self.data_dir / "requirements.sqlite3")
        self.config = config or RunConfig(mode="mock")

    # -- 入口 -------------------------------------------------------------

    def run(self, idea: str, *, name: str = "") -> dict[str, Any]:
        """把想法论证为设计规格，返回 ``{spec, board, run_id, status}``。"""
        idea = idea.strip()
        if not 1 <= len(idea) <= 10_000:
            raise RequirementsError("输入须为 1 到 10,000 个字符。")
        board = Blackboard(
            idea=idea,
            frame=Frame.model_validate(UNDECIDED),
            deliberation=Deliberation(
                delegated_decisions=self.config.decision_policy,
            ),
            engineering=Engineering(source_text=idea, max_parallel=self.config.max_parallel_tasks),
        )
        run_id = self.store.create(board, self.config, name or idea[:40])
        self.store.begin(run_id)
        model = ModelRunner(self.store, run_id, self.config)

        # 论证链：每个节点就地改黑板，再 publish 落版本。
        revision = 0
        try:
            revision = self._publish(run_id, revision, "frame", board)

            self._problem_explore(board, model)
            revision = self._publish(run_id, revision, "problem_explore", board)
            phases.define_problem(board, model)
            revision = self._publish(run_id, revision, "problem_definition", board)

            replies = self._diverge(board, model)
            rules.cluster(replies, board)
            revision = self._publish(run_id, revision, "cluster", board)
            phases.synthesize(board, model)
            revision = self._publish(run_id, revision, "synthesize", board)
            board.shortlist = [
                item.id for item in board.options if item.status not in {"merged", "superseded"}
            ]
            revision = self._publish(run_id, revision, "shortlist", board)
            if not board.shortlist:
                raise RequirementsError("专家未形成可讨论候选。")

            self._critique(board, model)
            revision = self._publish(run_id, revision, "critique", board)
            phases.respond(board, model)
            revision = self._publish(run_id, revision, "respond", board)

            self._score(board, model)
            revision = self._publish(run_id, revision, "score", board)
            self._select(board)
            revision = self._publish(run_id, revision, "select", board)
            if board.outcome == "partial":
                raise _PartialConvergence(board.stop_reason or "决策策略未通过裁决门")

            self._draft(board)
            revision = self._publish(run_id, revision, "draft", board)
            self._signoff(board, model)
            revision = self._publish(run_id, revision, "signoff", board)
            if board.outcome == "partial":
                raise _PartialConvergence(board.stop_reason or "签署未达收口门槛")

            spec = self._requirements_spec(board, model)
            revision = self._publish(run_id, revision, "requirements_spec", board)
        except _PartialConvergence:
            self.store.finish(run_id, "partial")
            return {
                "spec": None,
                "board": board,
                "run_id": run_id,
                "status": "partial",
                "reason": board.stop_reason,
            }
        finally:
            model.close()

        self.store.finish(run_id, "completed")
        return {
            "spec": spec,
            "board": board,
            "run_id": run_id,
            "status": "completed",
        }

    # -- 内部工具 ---------------------------------------------------------

    def _publish(self, run_id: str, base: int, stage: str, board: Blackboard) -> int:
        return self.store.publish(run_id, base, stage, board)

    def _parallel(self, fn):
        with ThreadPoolExecutor(max_workers=self.config.concurrency) as pool:
            futures = {role: pool.submit(fn, role) for role in ROLES}
            return {role: future.result() for role, future in futures.items()}

    # -- 节点 -------------------------------------------------------------

    def _problem_explore(self, board: Blackboard, model: ModelRunner) -> None:
        views = self._parallel(lambda role: phases.problem_view(board, role, model))
        ledger = board.deliberation
        ledger.problem_round += 1
        ledger.problem_views = {role: view.observations for role, view in views.items()}
        ledger.problem_ambiguity = {role: view.ambiguity for role, view in views.items() if view.ambiguity}

    def _diverge(self, board: Blackboard, model: ModelRunner) -> dict[Role, Divergence]:
        has_problem = bool(board.deliberation and board.deliberation.problem)

        def diverge(role: Role) -> Divergence:
            payload = {"idea": board.idea, "frame": board.frame.model_dump(),
                       **phases.exploration_context(board)}
            if has_problem:
                payload["candidate_limit"] = self.config.initial_candidate_limit
            reply = model.run(
                "diverge", role, payload, Divergence,
                lambda value: phases.validate_divergence(board, value),
            )
            return phases.grounded_divergence(board, reply)

        return self._parallel(diverge)

    def _critique(self, board: Blackboard, model: ModelRunner) -> None:
        from se_agent.core.schemas import Critique

        options = rules.shortlisted(board)
        replies: dict[Role, Critique] = {}
        for role in ROLES:
            payload = rules.critique_input(board, options)
            reply = model.run(
                "critique", role, rules.critique_targets(payload, role),
                Critique,
                lambda value, role=role, payload=payload: rules.validate_critique(
                    role, payload, value, allow_missing_checks=True,
                ),
            )
            replies[role] = reply
        rules.record_objections(board, {}, critiques=replies, options=options)

    def _score(self, board: Blackboard, model: ModelRunner) -> None:
        from se_agent.core.schemas import Scorecard

        options = rules.shortlisted(board)

        def assess(role: Role) -> Scorecard:
            option_ids = [item.id for item in options]
            payload = {
                "idea": board.idea,
                "frame": board.frame.model_dump(),
                "options": [item.model_dump() for item in options],
                "allowed_conditions": {
                    ref: rules.condition_status(board, ref) for ref in option_ids
                },
                "objections": [item.model_dump() for item in board.objections
                               if item.option_id in option_ids],
                "evidence": [item.model_dump() for item in board.evidence],
                "rubric": rules.scoring_rubric(self.config.weights),
            }
            return model.run(
                "score", role, payload, Scorecard,
                lambda reply, ids=option_ids: rules.validate_score(board, reply, ids),
            )

        board.scores = self._parallel(assess)

    def _select(self, board: Blackboard) -> None:
        controller = DeliberationController(self.config)
        selected = controller.recommend(board)
        if selected is None:
            raise RequirementsError("没有通过硬约束筛查的候选。")
        ranking = next(
            row for row in rules.rankings(board, self.config.weights)
            if row["option_id"] == selected.id
        )
        score = ranking["score"] if ranking["score"] is not None else "资料不足"
        record = Decision(
            id=f"DEC-{len(board.decisions) + 1:03}",
            kind="select", actor="orchestrator", answered_at=time.time(),
            value={"option_id": selected.id, "option_version": selected.version},
            reason=(
                f"按硬约束、重大异议及可验证前提筛选后排序。综合评分 {score}，"
                f"有效支持 {ranking['consensus']:.0%}。"
            ),
        )
        board.decisions.append(record)
        # 生成设计决策（ADR），供规格溯源与收敛判定使用。
        traceability.record_selection(board, selected, record, self.config)

        # 裁决门：开启决策策略时走 preflight（含裁决），否则走 evaluate 的 legacy 判定。
        if decision_policy.enabled(board):
            if candidate_deliberation(board, selected).scoring_eligible:
                opposition = {
                    role for role, row in role_scores(board, selected).items()
                    if row.stance == "oppose"
                } if rules.consensus(board, selected.id) < self.config.min_consensus else set()
                decision_policy.adjudicate(board, selected, record, roles=opposition)
            verdict = controller.preflight(board, selected, signed=False)
            if verdict.status not in {"CONTINUE", "CONDITIONAL"}:
                board.outcome, board.stop_reason = "partial", verdict.reason
        else:
            verdict = controller.evaluate(board, selected, signed=False)
            if verdict.status == "HUMAN_REQUIRED" and "USER-GOAL" not in verdict.pending_ids:
                # 存在需人工裁决的价值/需求异议：legacy 路径下无裁决机制，如实停下。
                board.outcome, board.stop_reason = "partial", verdict.reason
            elif verdict.status not in {"CONTINUE", "CONDITIONAL"}:
                board.outcome, board.stop_reason = "partial", verdict.reason
        board.deliberation.convergence = verdict

    def _draft(self, board: Blackboard) -> None:
        selection = next(item for item in reversed(board.decisions) if item.kind == "select")
        board.proposal = rules.compose(board, selection.value["option_id"], self.config.weights)

    def _signoff(self, board: Blackboard, model: ModelRunner) -> None:
        proposal = board.proposal
        option_id = proposal.option_id
        option = next(item for item in board.options if item.id == option_id)

        payload = {
            "proposal": proposal.model_dump(),
            "blocking_ids": rules.blocking_ids(board, option_id),
            "conditions": rules.condition_status(board, option_id),
            "allowed_block_basis_ids": sorted(rules.signoff_basis_ids(board, option)),
            "objections": [item.model_dump() for item in board.objections
                           if item.option_id == option_id],
        }

        def assess(role: Role) -> Signoff:
            return model.run(
                "signoff", role, payload, Signoff,
                lambda reply: rules.validate_signoff(board, reply),
            )

        board.signoffs = self._parallel(assess)
        board.review_snapshot_hash = digest(proposal.model_dump())
        verdict = DeliberationController(self.config).evaluate(board, option, signed=True)
        board.deliberation.convergence = verdict
        # 签署收口：CONVERGED/CONDITIONAL 为正常通过；开启决策策略时裁决通过的
        # ADJUDICATED 也算收口；其余（STAGNATED/HUMAN_REQUIRED/INFEASIBLE）如实停在 partial。
        if verdict.status not in {"CONVERGED", "CONDITIONAL", "ADJUDICATED"}:
            board.outcome, board.stop_reason = "partial", verdict.reason
            return
        # 方案确认：签署通过后批准选中的设计决策，供规格溯源使用。
        approval_id = f"DEC-{len(board.decisions) + 1:03}"
        for item in board.deliberation.design_decisions:
            if item.status == "proposed" and item.selected_option == option_id:
                item.status, item.approved_by = "approved", approval_id
        option.status = "selected"

    def _requirements_spec(self, board: Blackboard, model: ModelRunner) -> DesignSpecification:
        if board.outcome == "partial":
            raise RequirementsError(f"需求论证未收敛：{board.stop_reason or '未通过签署门槛'}")
        context = traceability.specification_context(board)
        spec = model.run(
            "requirements_spec", "user",
            {
                "想法": board.idea,
                "选定方案": traceability.proposal_for_specification(board, context),
                "尚未解决的评审条件": board.proposal_review_issues,
                **context,
            },
            DesignSpecification,
            lambda draft: validate_content(board, draft),
        )
        if board.deliberation:
            spec = traceability.retain_uncertainties(board, spec)
        board.engineering.requirements = spec
        board.engineering.requirements_approval = None
        return spec
