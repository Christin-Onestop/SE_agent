"""流程状态存储：把三条主线串成一条带人工检查门禁的线性流水线。

一条「端到端流程」（Flow）按固定顺序经过三个阶段：

    requirements ──► orchestration ──► delivery ──► done

每个阶段执行完产出后进入 ``awaiting_review``，停下等待人工检查；
检查人批准（approve）后进入下一阶段，编辑（edit）或驳回（reject）后
回到本阶段重跑。所有状态、产物与检查记录都落在 SQLite，重启不丢。

本模块只负责「状态 + 产物 + 检查记录」的持久化，不含任何业务规则；
阶段如何执行由 ``flow_engine.py`` 负责。
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

# 阶段顺序（线性、不可跳级）。
STAGES = ["requirements", "orchestration", "delivery"]

# 阶段内的状态。
STAGE_PENDING = "pending"            # 未开始
STAGE_RUNNING = "running"            # 执行中
STAGE_AWAITING = "awaiting_review"   # 已产出，等待人工检查
STAGE_APPROVED = "approved"          # 人工已批准，进入下一阶段
STAGE_FAILED = "failed"              # 执行失败

# 流程整体状态。
FLOW_ACTIVE = "active"      # 仍在进行（含等待检查）
FLOW_DONE = "done"          # 三阶段全部批准
FLOW_ABORTED = "aborted"    # 人工中止


class FlowError(RuntimeError):
    """流程状态非法（越级推进、重复批准、产物缺失等）。"""


class FlowStore:
    """SQLite 存储：流程、阶段状态、产物与检查记录。"""

    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _db(self, *, immediate: bool = False):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            if immediate:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS flows (
                    flow_id TEXT PRIMARY KEY,
                    idea TEXT NOT NULL,
                    name TEXT,
                    status TEXT NOT NULL,
                    current_stage TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS stage_state (
                    flow_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    artifact_json TEXT,
                    artifact_kind TEXT,
                    error TEXT,
                    run_count INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (flow_id, stage)
                );
                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    flow_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    action TEXT NOT NULL,          -- approve / edit / reject
                    comment TEXT,
                    artifact_before TEXT,          -- 编辑前的产物
                    artifact_after TEXT,           -- 编辑后的产物
                    reviewer TEXT,
                    created_at REAL NOT NULL
                );
                """
            )
            # 幂等迁移：为旧库补 ``target_dir`` 列（CREATE TABLE IF NOT EXISTS 对已有库不生效）。
            cols = {row["name"] for row in db.execute("PRAGMA table_info(flows)")}
            if "target_dir" not in cols:
                db.execute("ALTER TABLE flows ADD COLUMN target_dir TEXT NOT NULL DEFAULT ''")

    # -- 流程 -------------------------------------------------------------

    def create_flow(self, idea: str, *, name: str = "", target_dir: str = "") -> dict[str, Any]:
        idea = idea.strip()
        if not idea:
            raise FlowError("想法不能为空")
        flow_id = uuid4().hex[:12]
        now = time.time()
        with self._db() as db:
            db.execute(
                "INSERT INTO flows (flow_id, idea, name, status, current_stage, target_dir, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (flow_id, idea, name or idea[:40], FLOW_ACTIVE, STAGES[0], target_dir, now, now),
            )
        return self.get_flow(flow_id)

    def set_target_dir(self, flow_id: str, target_dir: str) -> dict[str, Any]:
        """设置/清空流程的交付目录（空字符串表示清空，回到「诚实未验收」）。"""
        with self._db() as db:
            cur = db.execute(
                "UPDATE flows SET target_dir = ?, updated_at = ? WHERE flow_id = ?",
                (target_dir, time.time(), flow_id),
            )
            if cur.rowcount == 0:
                raise FlowError(f"流程不存在：{flow_id}")
        return self.get_flow(flow_id)

    def get_flow(self, flow_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM flows WHERE flow_id = ?", (flow_id,)
            ).fetchone()
        if row is None:
            raise FlowError(f"流程不存在：{flow_id}")
        return dict(row)

    def list_flows(self) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM flows ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_stage_status(
        self,
        flow_id: str,
        stage: str,
        status: str,
        *,
        artifact: dict[str, Any] | None = None,
        artifact_kind: str | None = None,
        error: str | None = None,
        bump_run: bool = False,
    ) -> None:
        now = time.time()
        with self._db() as db:
            existing = db.execute(
                "SELECT run_count FROM stage_state WHERE flow_id = ? AND stage = ?",
                (flow_id, stage),
            ).fetchone()
            run_count = (existing["run_count"] if existing else 0) + (1 if bump_run else 0)
            db.execute(
                """
                INSERT INTO stage_state (flow_id, stage, status, artifact_json,
                    artifact_kind, error, run_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(flow_id, stage) DO UPDATE SET
                    status = excluded.status,
                    artifact_json = COALESCE(excluded.artifact_json, stage_state.artifact_json),
                    artifact_kind = COALESCE(excluded.artifact_kind, stage_state.artifact_kind),
                    error = excluded.error,
                    run_count = excluded.run_count,
                    updated_at = excluded.updated_at
                """,
                (
                    flow_id, stage, status,
                    json.dumps(artifact, ensure_ascii=False) if artifact is not None else None,
                    artifact_kind,
                    error,
                    run_count,
                    now,
                ),
            )
            db.execute(
                "UPDATE flows SET updated_at = ?, current_stage = ?, status = ? WHERE flow_id = ?",
                (now, stage, self._flow_status_for(stage, status, db, flow_id), flow_id),
            )

    @staticmethod
    def _flow_status_for(stage: str, status: str, db, flow_id: str) -> str:
        # 简化：流程状态由调用方在推进时显式设置；这里只保证 current_stage 一致。
        del db, flow_id
        if status == STAGE_APPROVED and stage == STAGES[-1]:
            return FLOW_DONE
        return FLOW_ACTIVE

    def get_stage(self, flow_id: str, stage: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM stage_state WHERE flow_id = ? AND stage = ?",
                (flow_id, stage),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        if data.get("artifact_json"):
            data["artifact"] = json.loads(data.pop("artifact_json"))
        else:
            data["artifact"] = None
        return data

    def list_stages(self, flow_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM stage_state WHERE flow_id = ? ORDER BY updated_at",
                (flow_id,),
            ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            data["artifact"] = json.loads(data["artifact_json"]) if data.get("artifact_json") else None
            data.pop("artifact_json", None)
            result.append(data)
        return result

    def add_review(
        self,
        flow_id: str,
        stage: str,
        action: str,
        *,
        comment: str = "",
        artifact_before: dict[str, Any] | None = None,
        artifact_after: dict[str, Any] | None = None,
        reviewer: str = "",
    ) -> dict[str, Any]:
        now = time.time()
        with self._db() as db:
            cur = db.execute(
                """
                INSERT INTO reviews (flow_id, stage, action, comment,
                    artifact_before, artifact_after, reviewer, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    flow_id, stage, action, comment,
                    json.dumps(artifact_before, ensure_ascii=False) if artifact_before is not None else None,
                    json.dumps(artifact_after, ensure_ascii=False) if artifact_after is not None else None,
                    reviewer, now,
                ),
            )
            review_id = cur.lastrowid
        return self.get_review(review_id)

    def get_review(self, review_id: int) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM reviews WHERE id = ?", (review_id,)
            ).fetchone()
        if row is None:
            raise FlowError(f"检查记录不存在：{review_id}")
        return dict(row)

    def list_reviews(self, flow_id: str, *, stage: str | None = None) -> list[dict[str, Any]]:
        with self._db() as db:
            if stage:
                rows = db.execute(
                    "SELECT * FROM reviews WHERE flow_id = ? AND stage = ? ORDER BY created_at",
                    (flow_id, stage),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM reviews WHERE flow_id = ? ORDER BY created_at",
                    (flow_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def set_flow_done(self, flow_id: str) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE flows SET status = ?, updated_at = ? WHERE flow_id = ?",
                (FLOW_DONE, time.time(), flow_id),
            )

    def set_flow_aborted(self, flow_id: str) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE flows SET status = ?, updated_at = ? WHERE flow_id = ?",
                (FLOW_ABORTED, time.time(), flow_id),
            )

    # -- 原子迁移（并发安全 + 崩溃恢复） ---------------------------------

    def claim_stage(self, flow_id: str, stage: str) -> bool:
        """单事务内把阶段从允许状态迁到 running，成功返回 True。

        仅当 ``flows.current_stage == stage`` 且阶段状态为 pending/failed 时
        才允许，避免两个并发 advance 同时执行同一阶段。
        """
        with self._db(immediate=True) as db:
            row = db.execute(
                "SELECT current_stage FROM flows WHERE flow_id = ?", (flow_id,)
            ).fetchone()
            if row is None:
                raise FlowError(f"流程不存在：{flow_id}")
            if row["current_stage"] != stage:
                return False
            cur = db.execute(
                """
                UPDATE stage_state
                SET status = ?, run_count = run_count + 1, error = NULL, updated_at = ?
                WHERE flow_id = ? AND stage = ? AND status IN (?, ?)
                """,
                (STAGE_RUNNING, time.time(), flow_id, stage, STAGE_PENDING, STAGE_FAILED),
            )
            if cur.rowcount == 0:
                # 阶段可能尚不存在（首次），或状态不允许。
                exists = db.execute(
                    "SELECT 1 FROM stage_state WHERE flow_id = ? AND stage = ?",
                    (flow_id, stage),
                ).fetchone()
                if exists:
                    return False
                db.execute(
                    "INSERT INTO stage_state (flow_id, stage, status, run_count, updated_at)"
                    " VALUES (?, ?, ?, 1, ?)",
                    (flow_id, stage, STAGE_RUNNING, time.time()),
                )
            return True

    def finish_stage(self, flow_id: str, stage: str, artifact: dict[str, Any], kind: str) -> None:
        """仅允许从 running 迁到 awaiting_review（CAS，防止慢执行覆盖新结果）。"""
        now = time.time()
        with self._db(immediate=True) as db:
            cur = db.execute(
                """
                UPDATE stage_state
                SET status = ?, artifact_json = ?, artifact_kind = ?, error = NULL, updated_at = ?
                WHERE flow_id = ? AND stage = ? AND status = ?
                """,
                (STAGE_AWAITING, json.dumps(artifact, ensure_ascii=False), kind, now,
                 flow_id, stage, STAGE_RUNNING),
            )
            if cur.rowcount == 0:
                raise FlowError(f"阶段 {stage} 不在执行中，无法完成")

    def fail_stage(self, flow_id: str, stage: str, error: str) -> None:
        """仅允许从 running 迁到 failed（CAS）。"""
        now = time.time()
        with self._db(immediate=True) as db:
            cur = db.execute(
                """
                UPDATE stage_state
                SET status = ?, error = ?, updated_at = ?
                WHERE flow_id = ? AND stage = ? AND status = ?
                """,
                (STAGE_FAILED, error, now, flow_id, stage, STAGE_RUNNING),
            )
            if cur.rowcount == 0:
                raise FlowError(f"阶段 {stage} 不在执行中，无法置为失败")

    def approve_stage(
        self,
        flow_id: str,
        stage: str,
        *,
        action: str,
        reviewer: str,
        comment: str,
        artifact_before: dict[str, Any] | None,
        artifact_after: dict[str, Any] | None,
        next_stage: str | None,
    ) -> None:
        """同一事务内：校验 awaiting → 写 review → 阶段置 approved → 推进 current_stage。

        ``next_stage`` 为 None 表示这是最后一段，流程置 done。
        """
        now = time.time()
        with self._db(immediate=True) as db:
            cur = db.execute(
                """
                UPDATE stage_state
                SET status = ?, artifact_json = ?, updated_at = ?
                WHERE flow_id = ? AND stage = ? AND status = ?
                """,
                (
                    STAGE_APPROVED,
                    json.dumps(artifact_after, ensure_ascii=False)
                    if artifact_after is not None else None,
                    now,
                    flow_id, stage, STAGE_AWAITING,
                ),
            )
            if cur.rowcount == 0:
                raise FlowError(f"阶段 {stage} 不在待检查状态，无法批准")
            db.execute(
                """
                INSERT INTO reviews (flow_id, stage, action, comment,
                    artifact_before, artifact_after, reviewer, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    flow_id, stage, action, comment,
                    json.dumps(artifact_before, ensure_ascii=False)
                    if artifact_before is not None else None,
                    json.dumps(artifact_after, ensure_ascii=False)
                    if artifact_after is not None else None,
                    reviewer, now,
                ),
            )
            if next_stage is None:
                db.execute(
                    "UPDATE flows SET status = ?, updated_at = ? WHERE flow_id = ?",
                    (FLOW_DONE, now, flow_id),
                )
            else:
                db.execute(
                    "UPDATE flows SET current_stage = ?, updated_at = ? WHERE flow_id = ?",
                    (next_stage, now, flow_id),
                )

    def reject_stage(
        self,
        flow_id: str,
        stage: str,
        *,
        reviewer: str,
        comment: str,
        artifact_before: dict[str, Any] | None,
    ) -> None:
        """同一事务内：校验 awaiting → 写 review → 阶段置 pending。"""
        now = time.time()
        with self._db(immediate=True) as db:
            cur = db.execute(
                "UPDATE stage_state SET status = ?, updated_at = ?"
                " WHERE flow_id = ? AND stage = ? AND status = ?",
                (STAGE_PENDING, now, flow_id, stage, STAGE_AWAITING),
            )
            if cur.rowcount == 0:
                raise FlowError(f"阶段 {stage} 不在待检查状态，无法驳回")
            db.execute(
                """
                INSERT INTO reviews (flow_id, stage, action, comment,
                    artifact_before, artifact_after, reviewer, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    flow_id, stage, "reject", comment,
                    json.dumps(artifact_before, ensure_ascii=False)
                    if artifact_before is not None else None,
                    None, reviewer, now,
                ),
            )

    def recover_running(self, flow_id: str | None = None) -> int:
        """把所有 running 阶段置为 failed（崩溃恢复），返回恢复条数。"""
        now = time.time()
        with self._db(immediate=True) as db:
            if flow_id:
                cur = db.execute(
                    "UPDATE stage_state SET status = ?, error = ?, updated_at = ?"
                    " WHERE flow_id = ? AND status = ?",
                    (STAGE_FAILED, "上次执行被中断，请重跑", now, flow_id, STAGE_RUNNING),
                )
            else:
                cur = db.execute(
                    "UPDATE stage_state SET status = ?, error = ?, updated_at = ?"
                    " WHERE status = ?",
                    (STAGE_FAILED, "上次执行被中断，请重跑", now, STAGE_RUNNING),
                )
            return cur.rowcount
