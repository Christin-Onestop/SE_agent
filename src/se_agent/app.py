"""顶层整合工作台：三条主线的统一入口。

这是 SE_agent 的「顶层整合界面」，把需求生成（A 线）、任务编排（B 线）、
交付验收（C/D 线）三条主线收进同一个 Streamlit 工作台，让一个想法从论证到
交付全链路在一个界面里走通。

设计取舍（相对原仓库 ``integration/app.py``）：

- **不重写业务**：需求论证复用 ``RequirementsEngine``，端到端复用 ``Pipeline``，
  证据回放复用 ``RunRecord``，讨论面板复用 ``render_discussion``，主题复用
  ``core/ui_theme.py``。本文件只负责「组装」，不做「实现」。
- **可离线**：默认 ``mode="mock"``，不配密钥也能端到端跑通，便于课堂演示与
  测试；真实模型在 ``.env`` 里配置密钥后切换即可。
- **诚实证据**：所有结论都来自证据链，不伪造状态；门禁不通过如实展示
  ``failed`` / ``partial``，绝不改写为完成。

运行：:

    streamlit run src/se_agent/app.py
    # 或
    python -m se_agent.app

页签：
- **总览**：三主线链路 + 快速入口。
- **需求论证**：输入想法 → 论证引擎 → 讨论面板 + 生成规格。
- **端到端**：一条命令跑 requirements → orchestration → delivery，看证据链。
- **运行台账**：浏览 data/runs 下的历史运行并回放证据。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import streamlit as st

from se_agent.core.ui_theme import inject_theme_system, render_sidebar_brand
from se_agent.pipeline.pipeline import Pipeline
from se_agent.pipeline.record import RunRecord
from se_agent.pipeline.stages import default_stages

# 数据目录：可用环境变量覆盖，默认仓库根下的 data/。
_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = str(_ROOT / "data")

st.set_page_config(
    page_title="SE_agent · 顶层整合工作台",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_theme_system()


# ---------------------------------------------------------------------------
# 页签路由
# ---------------------------------------------------------------------------

PAGES = {
    "总览": "overview",
    "需求论证": "requirements",
    "端到端流水线": "pipeline",
    "运行台账": "ledger",
}


def _data_dir() -> str:
    import os

    return os.environ.get("SE_AGENT_DATA_DIR", DEFAULT_DATA_DIR)


def main() -> None:
    render_sidebar_brand()
    st.sidebar.markdown("### 导航")
    choice = st.sidebar.radio(
        "选择页签",
        list(PAGES.keys()),
        label_visibility="collapsed",
    )
    page = PAGES[choice]

    if page == "overview":
        render_overview()
    elif page == "requirements":
        render_requirements()
    elif page == "pipeline":
        render_pipeline()
    elif page == "ledger":
        render_ledger()


# ---------------------------------------------------------------------------
# 总览
# ---------------------------------------------------------------------------

def render_overview() -> None:
    st.title("SE_agent · 顶层整合工作台")
    st.caption(
        "把一句想法，经多角色论证产出需求规格，再拆解为任务计划，最终生成代码并独立验收。"
    )

    st.markdown("### 三条主线")
    cols = st.columns(3)
    cards = [
        (
            "一 · 需求生成",
            "想法 → 多角色论证 → 需求规格",
            "`requirements/` · 黑板四角色论证 / 协商 / 收敛 / 追踪",
            "需求论证",
        ),
        (
            "二 · 需求解析",
            "规格 → 任务分解 → 编排器",
            "`orchestration/` · 规格导入 / 质量循环 / 状态机 / 交接包",
            "端到端流水线",
        ),
        (
            "三 · 项目实现",
            "方案 → 代码 → 验收",
            "`delivery/` · 清单哈希 / 测试冻结 / 独立验收 / RTM / 复验",
            "运行台账",
        ),
    ]
    for col, (title, flow, code, target) in zip(cols, cards):
        with col:
            st.markdown(f"**{title}**")
            st.markdown(flow)
            st.caption(code)
            if st.button(f"前往「{target}」", key=f"goto-{target}"):
                st.session_state["page"] = target

    st.markdown("### 快速开始")
    with st.expander("离线演示（不调用模型、不需要密钥）", expanded=True):
        st.markdown(
            """
1. 切到 **需求论证**，输入一句话想法（如「做一个校园学习助手」），
   论证引擎在 mock 模式下离线跑通，展示讨论面板并生成规格。
2. 切到 **端到端流水线**，用上一步的规格串起三阶段，看证据链。
3. 切到 **运行台账**，回放任意历史运行的证据。
"""
        )
    st.info("真实模型调用需在项目根复制 `.env.example` 为 `.env` 并填写密钥；离线演示无需密钥。")


# ---------------------------------------------------------------------------
# 需求论证
# ---------------------------------------------------------------------------

def render_requirements() -> None:
    st.title("需求论证")
    st.caption("一句话想法 → 多角色论证 → DesignSpecification")

    idea = st.text_area(
        "输入想法",
        value="做一个校园学习助手，帮助学生规划学习计划",
        height=96,
        max_chars=10_000,
    )
    name = st.text_input("任务名称（选填）", max_chars=60)

    mode = st.radio(
        "论证模式",
        ["mock（离线）", "real（需密钥）"],
        horizontal=True,
        index=0,
    )

    if not st.button("开始论证", type="primary", use_container_width=True):
        st.stop()

    from se_agent.core.schemas import RunConfig

    config = RunConfig(mode="mock" if mode.startswith("mock") else "auto")
    data_dir = _data_dir()

    with st.spinner("多角色论证中……"):
        try:
            from se_agent.pipeline.requirements_engine import RequirementsEngine

            engine = RequirementsEngine(data_dir, config=config)
            outcome = engine.run(idea, name=name)
        except Exception as exc:  # noqa: BLE001 —— 界面上如实展示任何失败
            st.error(f"论证失败：{exc}")
            st.stop()

    status = outcome["status"]
    if status == "partial":
        st.warning(f"论证停在 partial：{outcome.get('reason', '未提供原因')}")
    elif status == "completed":
        st.success("论证完成，已产出设计规格。")

    board = outcome.get("board")
    spec = outcome.get("spec")

    st.markdown("### 讨论面板")
    if board is not None:
        from se_agent.requirements.discussion_ui import render_discussion

        render_discussion(board, config, [], key="app-discussion")

    if spec is not None:
        st.markdown("### 设计规格")
        with st.expander("查看规格 JSON", expanded=True):
            st.json(spec.model_dump(mode="json") if hasattr(spec, "model_dump") else spec)
        payload = json.dumps(
            spec.model_dump(mode="json") if hasattr(spec, "model_dump") else spec,
            ensure_ascii=False,
            indent=2,
        )
        st.download_button(
            "下载规格 JSON",
            payload,
            file_name="design-spec.json",
            mime="application/json",
        )


# ---------------------------------------------------------------------------
# 端到端流水线
# ---------------------------------------------------------------------------

def render_pipeline() -> None:
    st.title("端到端流水线")
    st.caption("requirements → orchestration → delivery，一条命令串起三阶段。")

    col_idea, col_spec, col_plan, col_target = st.columns([2, 2, 2, 2])
    idea = col_idea.text_input("想法（无规格时用）", value="做一个校园学习助手")
    spec_path = col_spec.text_input("规格 JSON 路径（可选）", value="")
    plan_path = col_plan.text_input("任务计划 JSON 路径（可选）", value="")
    target_dir = col_target.text_input("交付目录（可选）", value="")

    if not st.button("运行流水线", type="primary", use_container_width=True):
        st.stop()

    run_id = st.session_state.get("pipeline_run_id") or time.strftime("run-%Y%m%d-%H%M%S")
    st.session_state["pipeline_run_id"] = run_id

    inputs: dict[str, Any] = {}
    if idea.strip():
        inputs["idea"] = idea.strip()
    if spec_path.strip():
        inputs["spec_path"] = spec_path.strip()
    if plan_path.strip():
        inputs["plan_path"] = plan_path.strip()
    if target_dir.strip():
        inputs["target_dir"] = target_dir.strip()

    data_dir = _data_dir()
    with st.spinner("流水线执行中……"):
        try:
            pipeline = Pipeline(run_id, stages=default_stages(), data_dir=data_dir)
            state = pipeline.run(**inputs)
        except Exception as exc:  # noqa: BLE001
            st.error(f"流水线失败：{exc}")
            st.stop()

    st.markdown(f"**运行编号**：`{run_id}`")
    if state.finished:
        st.success("流水线完成，全部阶段通过。")
    else:
        st.error(f"在阶段「{state.failed_stage}」失败：{state.failure_reason}")

    _render_stage_summary(run_id, data_dir)


def _render_stage_summary(run_id: str, data_dir: str) -> None:
    record = RunRecord(run_id, data_dir)
    summary = record.summary()
    stages = summary.get("stages", {})
    if not stages:
        st.info("暂无证据记录。")
        return
    st.markdown("### 阶段证据")
    rows = []
    for stage, agg in stages.items():
        status = "✅" if agg["failed"] == 0 else "❌"
        rows.append(
            {
                "阶段": stage,
                "步骤": agg["total"],
                "成功": agg["ok"],
                "失败": agg["failed"],
                "状态": status,
            }
        )
    st.dataframe(rows, use_container_width=True, hide_index=True)

    with st.expander("完整证据链（JSONL 回放）", expanded=False):
        for step in record.steps():
            st.markdown(
                f"`#{step.seq}` **{step.stage}** · `{step.action}` · `{step.status}`"
                + (f" — {step.reason}" if step.reason else "")
            )
            if step.checks:
                st.json(step.checks)


# ---------------------------------------------------------------------------
# 运行台账
# ---------------------------------------------------------------------------

def render_ledger() -> None:
    st.title("运行台账")
    st.caption("浏览历史运行并回放证据链。")

    data_dir = _data_dir()
    runs_root = Path(data_dir) / "runs"
    run_ids = _list_runs(runs_root)
    if not run_ids:
        st.info(f"暂无历史运行（`{runs_root}` 为空）。")
        return

    selected = st.selectbox("选择运行", run_ids)
    record = RunRecord(selected, data_dir)
    summary = record.summary()

    st.markdown(f"### `{selected}`")
    cols = st.columns(4)
    cols[0].metric("总步骤", summary.get("total_steps", 0))
    stage_count = len(summary.get("stages", {}))
    cols[1].metric("阶段数", stage_count)
    last = summary.get("last")
    cols[2].metric("最后状态", last.get("status", "—") if last else "—")
    verify = record.verify()
    cols[3].metric("证据一致", "✅" if verify.get("ok") else "❌")

    if not verify.get("ok"):
        st.error("证据链一致性校验未通过：" + "；".join(verify.get("problems", [])))

    st.markdown("### 证据回放")
    for step in record.steps():
        icon = "🟢" if step.status == "ok" else ("🔴" if step.status == "failed" else "⚪")
        st.markdown(
            f"{icon} `#{step.seq}` **{step.stage}** · `{step.action}` · `{step.status}`"
            + (f" — {step.reason}" if step.reason else "")
        )
        if step.output:
            with st.expander("输出", expanded=False):
                st.json(step.output)
        if step.checks:
            with st.expander("校验", expanded=False):
                st.json(step.checks)


def _list_runs(runs_root: Path) -> list[str]:
    if not runs_root.is_dir():
        return []
    runs = sorted(
        (d.name for d in runs_root.iterdir() if (d / "run-record.jsonl").exists()),
        reverse=True,
    )
    return runs


if __name__ == "__main__":
    main()
