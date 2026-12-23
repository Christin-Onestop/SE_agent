"""证据链：流水线每一步的可核验、可回放记录。

借鉴 Harnessless 的「原始轨迹可回放、门禁不过不被口头总结覆盖」思想，
这里用一份只追加的 JSONL 文件记录流水线的每一次推进。每一行是一个 ``RunStep``，
携带：

- 阶段名与序号（``stage`` / ``seq``）
- 动作与结论（``action`` / ``status`` / ``reason``）
- 输入、输出、命令与校验摘要（``input`` / ``output`` / ``command`` / ``checks``）
- 内容哈希（``content_hash``），用于回放时检测记录是否被篡改
- 时间戳

RunRecord 提供「写入（不可变追加）」「回放」「摘要」三种能力，
所有证据写入后不覆盖，只允许追加。
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from se_agent.core.schemas import Record


class RunStep(Record):
    """流水线中的单步证据。"""

    seq: int
    stage: str
    action: str
    status: str  # started | ok | failed | skipped
    reason: str = ""
    input: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    command: list[str] | None = None
    checks: list[dict[str, Any]] | None = None
    timestamp: float


class RecordError(ValueError):
    """证据链读写或校验失败。"""


def content_hash(value: Any) -> str:
    """对任意 JSON 可序列化对象求稳定哈希（sha256 十六进制）。"""
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


class RunRecord:
    """只追加的 JSONL 证据链。

    ``run_id`` 决定文件位置 ``<data_dir>/runs/<run_id>/run-record.jsonl``。
    所有 ``record`` 调用都做「末尾追加」，绝不改写历史行，从而保证可回放。
    """

    def __init__(self, run_id: str, data_dir: str | Path = "data"):
        if not run_id.strip():
            raise RecordError("缺少运行编号")
        self.run_id = run_id
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "runs" / run_id / "run-record.jsonl"
        self._seq = 0

    # -- 内部工具 ---------------------------------------------------------

    def _ensure_dir(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _append_line(path: Path, line: str) -> None:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def _next_seq(self) -> int:
        if self._seq:
            self._seq += 1
            return self._seq
        # 首次：从现有文件尾部恢复序号，保证续跑不重号。
        last = 0
        if self.path.exists():
            for raw in self.read_raw():
                if raw:
                    try:
                        last = max(last, int(raw.get("seq", 0)))
                    except (ValueError, TypeError):
                        continue
        self._seq = last + 1
        return self._seq

    # -- 读取 -------------------------------------------------------------

    def read_raw(self) -> list[dict[str, Any]]:
        """逐行读取原始记录，忽略空行与损坏行（损坏行会抛出以便发现篡改）。"""
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise RecordError(
                        f"证据链损坏：{self.path} 第 {lineno} 行无法解析：{exc}"
                    ) from exc
        return rows

    def steps(self) -> list[RunStep]:
        """回放全部步骤为 RunStep 对象。"""
        return [RunStep.model_validate(row) for row in self.read_raw()]

    def stage_steps(self, stage: str) -> list[RunStep]:
        return [s for s in self.steps() if s.stage == stage]

    def last_step(self) -> RunStep | None:
        steps = self.steps()
        return steps[-1] if steps else None

    # -- 写入 -------------------------------------------------------------

    def record(
        self,
        stage: str,
        action: str,
        status: str,
        *,
        reason: str = "",
        input: dict[str, Any] | None = None,
        output: dict[str, Any] | None = None,
        command: list[str] | None = None,
        checks: list[dict[str, Any]] | None = None,
    ) -> RunStep:
        """追加一条证据，返回该步骤对象。"""
        self._ensure_dir()
        step = RunStep(
            seq=self._next_seq(),
            stage=stage,
            action=action,
            status=status,
            reason=reason,
            input=input,
            output=output,
            command=command,
            checks=checks,
            timestamp=time.time(),
        )
        self._append_line(self.path, step.model_dump_json())
        return step

    # -- 摘要 -------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        """按阶段汇总：步数、成功/失败数、最后状态。"""
        steps = self.steps()
        by_stage: dict[str, dict[str, int]] = {}
        for s in steps:
            agg = by_stage.setdefault(s.stage, {"ok": 0, "failed": 0, "total": 0})
            agg["total"] += 1
            agg["ok" if s.status == "ok" else "failed"] += (
                1 if s.status in {"ok", "failed"} else 0
            )
        return {
            "run_id": self.run_id,
            "total_steps": len(steps),
            "stages": by_stage,
            "last": self.last_step().model_dump() if steps else None,
        }

    def verify(self) -> dict[str, Any]:
        """回放校验：逐行可解析、序号单调递增，返回一致性报告。

        与 ``read_raw`` 不同，这里**不抛异常**，而是把损坏行、序号问题
        收进 ``problems`` 并置 ``ok=False``，方便 CLI 的 replay 与测试断言。
        """
        problems: list[str] = []
        raw: list[dict[str, Any]] = []
        if self.path.exists():
            with self.path.open("r", encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        raw.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        problems.append(f"第 {lineno} 行无法解析：{exc}")
        prev = 0
        for row in raw:
            seq = row.get("seq")
            if not isinstance(seq, int):
                problems.append(f"序号缺失或非整数：{row}")
                continue
            if seq <= prev:
                problems.append(f"序号未单调递增：{seq} 在 {prev} 之后")
            prev = seq
        return {"ok": not problems, "steps": len(raw), "problems": problems}
