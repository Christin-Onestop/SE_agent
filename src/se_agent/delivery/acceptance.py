"""独立验收：在隔离副本中按冻结测试矩阵执行命令 / HTTP 用例并记录证据。

原则（NFR-03/NFR-04）：
- 先校验交付清单与冻结文件；冻结测试被改动时直接拒绝（需重新审批）。
- 所有用例在临时工作副本中执行，不修改交付目录，也不向子进程传递模型密钥、
  宿主机 Python 路径/用户站点包或代理设置（离线、可复现）。
- 只把真实执行且满足断言的用例记为 ``passed``；人工项记为 ``not_run``；
  0 个通过（全跳过、无测试）不算通过。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .change_package import load_package
from .common import safe_relative, sha256_file, write_json
from .manifest import ManifestError, verify_manifest

ACCEPTANCE_VERSION = "0.1"
ARTIFACT_TYPE = "delivery_acceptance"
OUTPUT_PREVIEW_LIMIT = 6000
MODEL_ENV_KEYS = {
    "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "OPENAI_API_KEY", "OPENAI_BASE_URL",
    "MODEL_BASE_URL", "MODEL_API_KEY", "MODEL_NAME",
}
# 宿主机 Python 环境会污染 sys.path / 用户站点包，导致验收通过依赖本机装了什么包。
HOST_PYTHON_ENV_KEYS = {
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
    "PYTHONEXECUTABLE", "PYTHONINSPECT", "PYTHONOPTIMIZE", "PYTHONBREAKPOINT",
    "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV",
    "GOOGLE_APPLICATION_CREDENTIALS", "AWS_SECRET_ACCESS_KEY",
}
SECRET_SUFFIXES = (
    "_API_KEY", "_APIKEY", "_TOKEN", "_SECRET", "_PASSWORD",
    "_ACCESS_KEY", "_PRIVATE_KEY", "_CREDENTIALS",
)
# 离线验收不允许经代理出网；本机 HTTP 用例也需绕过代理直连 127.0.0.1。
NO_PROXY_VALUE = "127.0.0.1,localhost,::1"


class AcceptanceError(ValueError):
    """验收前置条件不满足（清单、冻结文件、隔离执行环境等）。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_env() -> dict[str, str]:
    """构造离线验收环境：剔除密钥、宿主 Python 路径与代理，固定可复现的运行时。

    交付物应只依赖自身目录与标准库；若宿主机的 ``PYTHONPATH``、用户站点包或虚拟环境
    泄漏到子进程，同一份交付包在不同机器上会得到不同结论，独立验收就失去意义。
    """
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper in MODEL_ENV_KEYS or upper in HOST_PYTHON_ENV_KEYS:
            continue
        if upper.endswith(SECRET_SUFFIXES) or upper.endswith("_PROXY"):
            continue
        env[key] = value
    env.update({
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONHASHSEED": "0",
        "NO_PROXY": NO_PROXY_VALUE,
    })
    return env


def _decode(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    return data.decode("utf-8", errors="replace")


def judge_command_output(command: list[str], returncode: int, output: str) -> tuple[bool, str]:
    """根据退出码与输出判定命令用例；pytest/unittest 零通过或全跳过不算通过。"""
    if returncode != 0:
        return False, f"退出码 {returncode}"
    joined = " ".join(command).lower()
    lowered = output.lower()
    if "pytest" in joined:
        if "no tests ran" in lowered or re.search(r"collected 0 items", lowered):
            return False, "没有执行到任何测试用例"
        match = re.search(r"(\d+) passed", lowered)
        passed = int(match.group(1)) if match else 0
        if passed < 1:
            return False, "没有通过的测试（0 passed；skipped/空用例不算通过）"
    if "unittest" in joined:
        if "ran 0 tests" in lowered:
            return False, "没有执行到任何测试用例"
        ran = re.search(r"ran (\d+) tests?", lowered)
        skipped = re.search(r"skipped=(\d+)", lowered)
        if ran:
            effective = int(ran.group(1)) - (int(skipped.group(1)) if skipped else 0)
            if effective < 1:
                return False, "没有通过的测试（skipped/空用例不算通过）"
    return True, ""


def _result(case: dict[str, Any], *, status: str, reason: str, output: str, exit_code: int | None,
            started: float, **extra: Any) -> dict[str, Any]:
    return {
        "id": case["id"],
        "requirement_ids": list(case["requirement_ids"]),
        "title": case["title"],
        "kind": case["kind"],
        "status": status,
        "reason": reason,
        "exit_code": exit_code,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "output": output[:OUTPUT_PREVIEW_LIMIT],
        **extra,
    }


def _run_command_case(case: dict[str, Any], work: Path, env: dict[str, str]) -> dict[str, Any]:
    started = time.monotonic()
    command = resolve_argv(case["command"])
    try:
        completed = subprocess.run(
            command, cwd=work, capture_output=True,
            timeout=case["timeout_seconds"], env=env,
        )
    except subprocess.TimeoutExpired as exc:
        output = _decode(exc.stdout) + _decode(exc.stderr)
        return _result(
            case, status="failed", reason=f"执行超时（{case['timeout_seconds']}s）",
            output=output, exit_code=None, started=started,
        )
    except OSError as exc:
        return _result(
            case, status="failed", reason=f"无法执行命令：{exc}",
            output="", exit_code=None, started=started,
        )
    output = _decode(completed.stdout) + _decode(completed.stderr)
    ok, reason = judge_command_output(command, completed.returncode, output)
    return _result(
        case, status="passed" if ok else "failed", reason=reason,
        output=output, exit_code=completed.returncode, started=started,
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _substitute(value: str, port: int | None) -> str:
    return value.replace("{port}", str(port)) if port is not None else value


PYTHON_TOKEN = "{python}"


def resolve_argv(argv: list[str], *, port: int | None = None) -> list[str]:
    """把冻结矩阵里的可移植占位符解析为本机解释器与运行时端口。

    ``{python}`` 替换为当前 ``sys.executable``，``{port}`` 替换为自动分配的端口；
    这样冻结的测试矩阵不会绑定某台机器的解释器绝对路径，可在 Windows/Ubuntu/CI 间复用。
    """
    resolved = [part.replace(PYTHON_TOKEN, sys.executable) for part in argv]
    return [_substitute(part, port) for part in resolved]


def _fetch(url: str, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()


def _check_payload(case: dict[str, Any], payload: Any) -> str | None:
    expectation = case["expect_json"]
    if expectation == "array_non_empty" and (not isinstance(payload, list) or not payload):
        return "响应不是非空 JSON 数组"
    if expectation == "object" and not isinstance(payload, dict):
        return "响应不是 JSON 对象"
    fields = case["required_fields"]
    if not fields:
        return None
    items = payload if isinstance(payload, list) else [payload]
    if not items:
        return "响应没有可检查的对象"
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            return f"第 {index + 1} 项不是 JSON 对象"
        for field in fields:
            if field not in item:
                return f"第 {index + 1} 项缺少字段 {field}"
            value = item[field]
            if value is None or (isinstance(value, str) and not value.strip()):
                return f"第 {index + 1} 项的字段 {field} 为空"
    return None


def _run_http_case(case: dict[str, Any], work: Path, env: dict[str, str]) -> dict[str, Any]:
    started = time.monotonic()
    port = case.get("port")
    needs_port = any("{port}" in part for part in case["start_command"]) or "{port}" in case["url"]
    if needs_port and port is None:
        port = _free_port()
    argv = resolve_argv(case["start_command"], port=port)
    url = _substitute(case["url"], port)
    deadline = time.monotonic() + case["startup_timeout_seconds"]
    with tempfile.TemporaryFile() as log:
        try:
            process = subprocess.Popen(
                argv, cwd=work, stdout=log, stderr=subprocess.STDOUT, env=env,
            )
        except OSError as exc:
            return _result(
                case, status="failed", reason=f"无法启动服务：{exc}", output="",
                exit_code=None, started=started,
            )
        try:
            status_code: int | None = None
            body = b""
            reason = ""
            last_error = ""
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    reason = f"服务提前退出（退出码 {process.returncode}）"
                    break
                try:
                    status_code, body = _fetch(url, min(1.0, case["timeout_seconds"]))
                    break
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    last_error = str(exc)
                    time.sleep(0.15)
            else:
                reason = f"服务在启动超时内未就绪：{last_error}"
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
            log.seek(0)
            server_output = _decode(log.read())

    if status_code is None:
        return _result(
            case, status="failed", reason=reason or "服务未就绪",
            output=server_output, exit_code=process.returncode, started=started,
        )
    exit_code = process.returncode
    if status_code != case["expect_status"]:
        return _result(
            case, status="failed",
            reason=f"期望 HTTP {case['expect_status']}，实际 {status_code}",
            output=f"HTTP {status_code}\n{body[:2000]!r}\n{server_output}",
            exit_code=exit_code, started=started, http_status=status_code,
        )
    try:
        payload = json.loads(body.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        return _result(
            case, status="failed", reason=f"响应不是有效 JSON：{exc}",
            output=f"HTTP {status_code}\n{body[:2000]!r}\n{server_output}",
            exit_code=exit_code, started=started, http_status=status_code,
        )
    problem = _check_payload(case, payload)
    if problem:
        return _result(
            case, status="failed", reason=problem,
            output=f"HTTP {status_code}\n{json.dumps(payload, ensure_ascii=False)[:2000]}\n{server_output}",
            exit_code=exit_code, started=started, http_status=status_code,
        )
    return _result(
        case, status="passed", reason="",
        output=f"HTTP {status_code}\n{server_output}",
        exit_code=exit_code, started=started, http_status=status_code,
    )


def _run_case(case: dict[str, Any], work: Path, env: dict[str, str]) -> dict[str, Any]:
    if case["kind"] == "command":
        return _run_command_case(case, work, env)
    if case["kind"] == "http":
        return _run_http_case(case, work, env)
    started = time.monotonic()
    return _result(
        case, status="not_run", reason="人工验收项：自动验收不判定通过",
        output=case["instructions"], exit_code=None, started=started,
    )


def _stage_workdir(target: Path, tests_dir: Path | None) -> Path:
    """复制交付目录到临时工作副本，并叠加冻结验收测试。"""
    for entry in target.rglob("*"):
        if entry.is_symlink():
            raise AcceptanceError(f"交付目录不允许包含符号链接：{entry}")
    temp_root = Path(tempfile.mkdtemp(prefix="se-agent-acceptance-"))
    work = temp_root / "work"
    work.mkdir()
    shutil.copytree(target, work, dirs_exist_ok=True)
    if tests_dir is not None:
        for entry in sorted(tests_dir.rglob("*")):
            if entry.is_symlink():
                raise AcceptanceError(f"冻结验收测试不允许符号链接：{entry}")
            if not entry.is_file():
                continue
            relative = entry.relative_to(tests_dir).as_posix()
            safe_relative(relative, label="冻结验收测试路径", error=AcceptanceError)
            destination = work / "tests" / relative
            if destination.exists():
                if not destination.is_file() or destination.read_bytes() != entry.read_bytes():
                    raise AcceptanceError(
                        f"冻结验收测试与交付目录同名文件不一致：tests/{relative}"
                    )
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(entry.read_bytes())
    return temp_root


def _write_outputs(output_dir: Path, report: dict[str, Any]) -> None:
    logs = output_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    for case in report["cases"]:
        body = [
            f"case: {case['id']}",
            f"title: {case['title']}",
            f"kind: {case['kind']}",
            f"requirements: {', '.join(case['requirement_ids'])}",
            f"status: {case['status']}",
            f"reason: {case['reason']}",
            f"exit_code: {case['exit_code']}",
            f"http_status: {case.get('http_status')}",
            "",
            case.get("output", ""),
        ]
        (logs / f"{case['id']}.log").write_text("\n".join(body) + "\n", encoding="utf-8")
    write_json(output_dir / "acceptance.json", report)


def run_acceptance(
    target_dir: str | Path,
    package_dir: str | Path,
    *,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """对交付目录执行冻结测试矩阵，返回验收报告；不修改交付目录。"""
    target = Path(target_dir).resolve()
    if not target.is_dir():
        raise AcceptanceError(f"交付目录不存在：{target}")
    package = load_package(package_dir)
    matrix = package["matrix"]
    try:
        manifest = verify_manifest(target)
    except ManifestError as exc:
        raise AcceptanceError(f"交付目录清单校验失败：{exc}") from exc
    for path, expected in matrix.get("frozen_files", {}).items():
        frozen_path = target / path
        if not frozen_path.is_file() or sha256_file(frozen_path) != expected:
            raise AcceptanceError(f"冻结文件被修改或缺失：{path}（须按流程重新审批测试冻结）")

    started_at = _now()
    temp_root = _stage_workdir(target, package["tests_dir"])
    try:
        work = temp_root / "work"
        env = _clean_env()
        results = [_run_case(case, work, env) for case in matrix["cases"]]
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    summary = {"total": len(results), "passed": 0, "failed": 0, "not_run": 0}
    for item in results:
        summary[item["status"]] = summary.get(item["status"], 0) + 1
    complete = summary["total"] > 0 and summary["passed"] == summary["total"]
    if complete:
        status = "passed"
    elif summary["failed"] > 0:
        status = "failed"
    else:
        status = "unverified"
    report: dict[str, Any] = {
        "acceptance_version": ACCEPTANCE_VERSION,
        "artifact_type": ARTIFACT_TYPE,
        "status": status,
        "complete": complete,
        "spec_ref": matrix["spec_ref"],
        "matrix_hash": matrix["matrix_hash"],
        "package_hash": package["package_hash"],
        "target_manifest_root_hash": manifest["root_hash"],
        "summary": summary,
        "cases": results,
        "started_at": started_at,
        "finished_at": _now(),
    }
    if output_dir is not None:
        _write_outputs(Path(output_dir), report)
    return report
