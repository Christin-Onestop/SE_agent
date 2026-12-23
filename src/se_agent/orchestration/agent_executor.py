"""调用模型生成任务文件，并保存原始响应、文件与 SHA-256 证据。"""
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath

from se_agent.core.models import configured_model

from .agent import ModelRequestError, request_json, response_tokens
from .engine import TaskStatus
from .plan import PlanError


def _executor_label() -> str:
    """如实记录本次执行使用的模型标识（不发起请求）。"""
    try:
        return f"model:{configured_model().model}"
    except ValueError:
        return "model:unconfigured"


def execute_agent(engine, task, root):
    if task["type"] == "human":
        raise PlanError("人工任务需登记人工结果")
    if not str(getattr(engine, "specification", "")).strip():
        raise PlanError(
            "计划缺少完整 specification；请重新 decompose 或为旧计划补充规格后再执行"
        )
    previous_result = engine.records[task["id"]].result
    engine.start(task["id"])
    record = engine.records[task["id"]]
    target = root / task["id"] / f"attempt-{record.attempts}"
    try:
        target.mkdir(parents=True, exist_ok=False)
        context = {}
        for previous in engine.artifact_prerequisites(task["id"]):
            evidence_path = Path(previous.result or "")
            evidence = json.loads(evidence_path.read_text(encoding="utf-8-sig"))
            for relative in evidence["files"]:
                source = (evidence_path.parent / relative).resolve()
                if not source.is_relative_to(evidence_path.parent.resolve()):
                    raise PlanError("依赖产物路径越界")
                context[relative] = source.read_text(encoding="utf-8-sig")
        payload = {
            "specification": engine.specification,
            "task": task,
            "output_owners": {path: item["id"] for item in engine.plan["tasks"]
                              for path in item["outputs"]},
            "approved_change_request": engine.plan.get("change_request"),
            "dependencies": context,
            "上次失败或退回原因": previous_result,
        }
        response_tokens.set(None)
        response, raw = request_json(
            "Only generate task.outputs, never other output_owners files. Reference their exact paths. Implement this task. Return a JSON object with files mapping relative path to complete "
            "UTF-8 source text. Generate exactly the declared outputs. Use the dependency files as "
            "the interface contract. For Python use the standard library; HTML/CSS/JS follow the specification. "
            "If a previous failure or rejection reason is provided, fix that cause instead of repeating it. "
            'Schema: {"files": {"relative/path": "full text"}}. Do not return an array or markdown fences.\n'
            + json.dumps(payload, ensure_ascii=False),
            capture=True,
        )
        (target / "model-response.json").write_text(
            json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        files = response.get("files") if isinstance(response, dict) else None
        if not isinstance(files, dict):
            raise PlanError("模型 files 字段必须是路径到文件内容的对象")
        if set(files) != set(task["outputs"]):
            missing = sorted(set(task["outputs"]) - set(files))
            extra = sorted(set(files) - set(task["outputs"]))
            raise PlanError(f"产物不匹配，缺少 {missing}，额外 {extra}")
        for relative, content in files.items():
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts or "\\" in relative or ":" in relative:
                raise PlanError("模型产物路径非法")
            if not isinstance(content, str):
                raise PlanError("模型产物必须是文本")
            if relative.endswith(".py"):
                ast.parse(content, filename=relative)

        hashes = {}
        for relative, content in files.items():
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
            hashes[relative] = hashlib.sha256(destination.read_bytes()).hexdigest()
        evidence = target / "evidence.json"
        evidence.write_text(
            json.dumps(
                {
                    "task": task["id"],
                    "attempt": record.attempts,
                    "files": list(files),
                    "sha256": hashes,
                    "checks": [
                        "syntax: " + name for name in files if name.endswith(".py")
                    ],
                    "executor": _executor_label(),
                    "tokens": response_tokens.get(),
                    "behavior_verified": False,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except ModelRequestError as exc:
        _write_error(target, exc.raw, str(exc))
        _fail_if_running(engine, task["id"], f"模型请求失败：{exc}")
        raise PlanError(f"Agent 执行失败：{exc}") from exc
    except PlanError as exc:
        _write_error(target, None, str(exc))
        _fail_if_running(engine, task["id"], str(exc))
        raise
    except Exception as exc:
        _write_error(target, None, f"{type(exc).__name__}: {exc}")
        _fail_if_running(engine, task["id"], f"{type(exc).__name__}: {exc}")
        raise PlanError(f"Agent 执行失败：{type(exc).__name__}") from exc
    engine.submit_result(task["id"], str(evidence))
    return evidence


def _write_error(target: Path, raw: str | None, message: str) -> None:
    try:
        target.mkdir(parents=True, exist_ok=True)
        (target / "error.json").write_text(
            json.dumps({"error": message, "raw_saved": raw is not None}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if raw is not None:
            (target / "model-response.raw.txt").write_text(raw, encoding="utf-8")
    except OSError:
        pass


def _fail_if_running(engine, task_id: str, reason: str) -> None:
    try:
        if engine.records[task_id].status.value == "running":
            engine.fail(task_id, reason)
    except Exception:
        pass

def run_trial(engine, plan, root):
    """Continue one trial from its verified checkpoints, without signing off tasks."""
    engine.verify_trial_checkpoint()
    tasks = {task["id"]: task for task in plan["tasks"] if task["type"] != "human"}
    for key, record in engine.records.items():
        if key in tasks and record.status == TaskStatus.AWAITING_ACCEPTANCE:
            engine.verify_trial_artifact(key)
        elif key in tasks and record.status == TaskStatus.FAILED:
            engine.retry(key)

    while ready := [key for key in engine.ready_tasks() if key in tasks]:
        task_id = ready[0]
        try:
            execute_agent(engine, tasks[task_id], root)
            engine.verify_trial_artifact(task_id)
        except PlanError as exc:
            raise PlanError(f"{task_id}：{exc}") from exc
    return engine.records


def generate_trial(engine, plan, root):
    """Retry invalid generated outputs, never bypass checkpoint validation."""
    retries = {}
    while True:
        try:
            return run_trial(engine, plan, root)
        except PlanError as exc:
            failed = [k for k, r in engine.records.items() if r.status == TaskStatus.FAILED]
            if len(failed) != 1 or not str(exc).startswith(failed[0] + "："):
                raise
            key = failed[0]
            if retries.get(key, 0) >= 2 or "HTTP 40" in str(exc):
                raise
            retries[key] = retries.get(key, 0) + 1
