"""测试矩阵（冻结测试产物）：从规格验收条件出发的独立验收用例清单。

矩阵记录每条需求对应的验收用例、执行方式与冻结文件哈希，并用 ``matrix_hash``
绑定内容；规格变更或未重新审批的改动都会使冻结校验失败（FR-25/FR-27）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .common import content_hash, safe_relative
from .spec import normalize_spec

MATRIX_VERSION = "0.1"
ARTIFACT_TYPE = "delivery_test_plan"
CASE_ID = re.compile(r"^TC-[0-9]{3,}$")
HASH_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
CASE_KINDS = {"command", "http", "manual"}
CASE_FIELDS = {
    "command": {"id", "requirement_ids", "title", "kind", "command", "timeout_seconds"},
    "http": {
        "id", "requirement_ids", "title", "kind", "start_command", "url", "method",
        "expect_status", "expect_json", "required_fields", "timeout_seconds",
        "startup_timeout_seconds", "port",
    },
    "manual": {"id", "requirement_ids", "title", "kind", "instructions"},
}


class TestMatrixError(ValueError):
    """测试矩阵不满足冻结与可执行约束。"""

    __test__ = False


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TestMatrixError(f"{label}不能为空")
    return value.strip()


def _string_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise TestMatrixError(f"{label}必须是非空字符串数组")
    return [_string(item, f"{label} 的每一项") for item in value]


def _integer(value: Any, label: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise TestMatrixError(f"{label}必须是 {minimum}–{maximum} 的整数：{value!r}")
    return value


def _normalize_case(case: Any, requirement_ids: set[str], position: int) -> dict[str, Any]:
    if not isinstance(case, dict):
        raise TestMatrixError(f"cases[{position}] 必须是对象")
    case_id = _string(case.get("id"), f"cases[{position}].id")
    if not CASE_ID.fullmatch(case_id):
        raise TestMatrixError(f"测试用例编号格式错误（应为 TC-001 形式）：{case_id!r}")
    kind = case.get("kind")
    if kind not in CASE_KINDS:
        raise TestMatrixError(f"{case_id} 的 kind 不支持：{kind!r}")
    unknown = set(case) - CASE_FIELDS[kind]
    if unknown:
        raise TestMatrixError(f"{case_id} 含未声明字段：{', '.join(sorted(unknown))}")
    refs = case.get("requirement_ids")
    if not isinstance(refs, list) or not refs:
        raise TestMatrixError(f"{case_id} 必须关联至少一条需求")
    refs = [_string(ref, f"{case_id} 的 requirement_ids") for ref in refs]
    if len(refs) != len(set(refs)):
        raise TestMatrixError(f"{case_id} 的 requirement_ids 存在重复")
    missing = sorted(set(refs) - requirement_ids)
    if missing:
        raise TestMatrixError(f"{case_id} 引用了规格中不存在的需求：{', '.join(missing)}")

    result: dict[str, Any] = {
        "id": case_id,
        "requirement_ids": refs,
        "title": _string(case.get("title"), f"{case_id}.title"),
        "kind": kind,
    }
    if kind == "command":
        result["command"] = _string_list(case.get("command"), f"{case_id}.command")
        result["timeout_seconds"] = _integer(
            case.get("timeout_seconds", 60), f"{case_id}.timeout_seconds", 1, 600
        )
    elif kind == "http":
        result["start_command"] = _string_list(
            case.get("start_command"), f"{case_id}.start_command"
        )
        url = _string(case.get("url"), f"{case_id}.url")
        if not url.startswith(("http://", "https://")):
            raise TestMatrixError(f"{case_id}.url 必须以 http:// 或 https:// 开头")
        result["url"] = url
        method = _string(case.get("method", "GET"), f"{case_id}.method").upper()
        if method != "GET":
            raise TestMatrixError(f"{case_id}.method 目前只支持只读 GET：{method!r}")
        result["method"] = method
        result["expect_status"] = _integer(
            case.get("expect_status", 200), f"{case_id}.expect_status", 100, 599
        )
        expect_json = case.get("expect_json", "any")
        if expect_json not in {"array_non_empty", "object", "any"}:
            raise TestMatrixError(f"{case_id}.expect_json 不支持：{expect_json!r}")
        result["expect_json"] = expect_json
        fields = case.get("required_fields", [])
        if not isinstance(fields, list):
            raise TestMatrixError(f"{case_id}.required_fields 必须是数组")
        result["required_fields"] = [
            _string(field, f"{case_id}.required_fields 的每一项") for field in fields
        ]
        result["timeout_seconds"] = _integer(
            case.get("timeout_seconds", 10), f"{case_id}.timeout_seconds", 1, 120
        )
        result["startup_timeout_seconds"] = _integer(
            case.get("startup_timeout_seconds", 15),
            f"{case_id}.startup_timeout_seconds", 1, 120,
        )
        if "port" in case:
            result["port"] = _integer(case["port"], f"{case_id}.port", 1, 65535)
    else:
        result["instructions"] = _string(case.get("instructions"), f"{case_id}.instructions")
    return result


def validate_cases(cases: Any, requirement_ids: set[str]) -> list[dict[str, Any]]:
    """校验并规范化用例列表；空列表、重复编号、未知需求都拒绝。"""
    if not isinstance(cases, list) or not cases:
        raise TestMatrixError("测试矩阵必须包含至少一个验收用例")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for position, case in enumerate(cases):
        row = _normalize_case(case, requirement_ids, position)
        if row["id"] in seen:
            raise TestMatrixError(f"测试用例编号重复：{row['id']}")
        seen.add(row["id"])
        normalized.append(row)
    return normalized


def _normalize_frozen_files(value: Any) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TestMatrixError("frozen_files 必须是路径到哈希的对象")
    normalized: dict[str, str] = {}
    for path, digest in value.items():
        safe_relative(path, label="冻结文件", error=TestMatrixError)
        if not isinstance(digest, str) or not HASH_PATTERN.fullmatch(digest):
            raise TestMatrixError(f"冻结文件哈希格式错误：{path} → {digest!r}")
        normalized[path] = digest
    return normalized


def matrix_hash(matrix: dict[str, Any]) -> str:
    """计算测试矩阵哈希（排除 matrix_hash 自身）。"""
    return content_hash({key: value for key, value in matrix.items() if key != "matrix_hash"})


def build_test_matrix(
    spec: dict[str, Any],
    cases: Any,
    *,
    approved_by: str,
    frozen_files: dict[str, str] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """由规格、用例与冻结文件初始化测试矩阵并写入 ``matrix_hash``。"""
    normalized = normalize_spec(spec)
    approver = _string(approved_by, "approved_by（审批/签署测试矩阵的人）")
    requirement_ids = {row["id"] for row in normalized["requirements"]}
    matrix: dict[str, Any] = {
        "test_plan_version": MATRIX_VERSION,
        "artifact_type": ARTIFACT_TYPE,
        "spec_ref": {
            "spec_id": normalized["spec_id"],
            "spec_hash": normalized["spec_hash"],
        },
        "approved_by": approver,
        "cases": validate_cases(cases, requirement_ids),
        "frozen_files": _normalize_frozen_files(frozen_files),
        "notes": notes if isinstance(notes, str) else "",
    }
    matrix["matrix_hash"] = matrix_hash(matrix)
    return matrix


def validate_test_matrix(matrix: Any, spec: dict[str, Any]) -> dict[str, Any]:
    """校验矩阵结构、自身哈希、规格引用与冻结文件字段；不一致即抛出。"""
    if not isinstance(matrix, dict):
        raise TestMatrixError("测试矩阵根节点必须是对象")
    if matrix.get("test_plan_version") != MATRIX_VERSION:
        raise TestMatrixError(f"test_plan_version 必须为 {MATRIX_VERSION}")
    if matrix.get("artifact_type") != ARTIFACT_TYPE:
        raise TestMatrixError("测试矩阵 artifact_type 不正确")
    normalized = normalize_spec(spec)
    ref = matrix.get("spec_ref")
    if not isinstance(ref, dict):
        raise TestMatrixError("测试矩阵缺少 spec_ref")
    if ref.get("spec_id") != normalized["spec_id"] or ref.get("spec_hash") != normalized["spec_hash"]:
        raise TestMatrixError("规格已变更：测试矩阵引用的规格与当前不一致，须重新生成并审批")
    _string(matrix.get("approved_by"), "测试矩阵 approved_by")
    requirement_ids = {row["id"] for row in normalized["requirements"]}
    validate_cases(matrix.get("cases"), requirement_ids)
    _normalize_frozen_files(matrix.get("frozen_files", {}))
    recorded = matrix.get("matrix_hash")
    if not isinstance(recorded, str) or recorded != matrix_hash(matrix):
        raise TestMatrixError("测试矩阵哈希校验失败：测试矩阵可能被修改，须重新审批")
    if not isinstance(matrix.get("notes", ""), str):
        raise TestMatrixError("测试矩阵 notes 必须是字符串")
    return matrix


def load_test_matrix(path: str | Path, spec: dict[str, Any]) -> dict[str, Any]:
    """读取并校验测试矩阵文件。"""
    source = Path(path)
    if not source.is_file():
        raise TestMatrixError(f"找不到测试矩阵文件：{source}")
    try:
        matrix = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise TestMatrixError(f"测试矩阵不是有效 JSON：{exc}") from exc
    return validate_test_matrix(matrix, spec)


def _runtime_config(runtime: Any) -> dict[str, Any]:
    if runtime is None:
        return {}
    if not isinstance(runtime, dict):
        raise TestMatrixError("runtime 必须是对象")
    allowed = {"start_command", "base_url", "test_command", "http_paths", "required_fields"}
    unknown = set(runtime) - allowed
    if unknown:
        raise TestMatrixError(f"runtime 含未声明字段：{', '.join(sorted(unknown))}")
    config: dict[str, Any] = {}
    if "start_command" in runtime:
        config["start_command"] = _string_list(runtime["start_command"], "runtime.start_command")
    if "base_url" in runtime:
        url = _string(runtime["base_url"], "runtime.base_url")
        if not url.startswith(("http://", "https://")):
            raise TestMatrixError("runtime.base_url 必须以 http:// 或 https:// 开头")
        config["base_url"] = url.rstrip("/")
    if "test_command" in runtime:
        config["test_command"] = _string_list(runtime["test_command"], "runtime.test_command")
    if "http_paths" in runtime:
        paths = runtime["http_paths"]
        if not isinstance(paths, dict):
            raise TestMatrixError("runtime.http_paths 必须是需求编号到路径的对象")
        config["http_paths"] = {
            _string(req, "runtime.http_paths 的键"): _string(path, f"runtime.http_paths[{req}]")
            for req, path in paths.items()
        }
    if "required_fields" in runtime:
        fields = runtime["required_fields"]
        if not isinstance(fields, dict):
            raise TestMatrixError("runtime.required_fields 必须是需求编号到字段数组的对象")
        config["required_fields"] = {
            _string(req, "runtime.required_fields 的键"): _string_list(
                names, f"runtime.required_fields[{req}]"
            )
            for req, names in fields.items()
        }
    return config


_FIELD_HINT = re.compile(
    r"含\s*([a-z_][a-z0-9_]*(?:\s*[、,，/与和]\s*[a-z_][a-z0-9_]*)+)"
)
_GET_HINT = re.compile(r"GET\s+(/[A-Za-z0-9_./{}-]*)")


def generate_cases(spec: dict[str, Any], runtime: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """按规格验收条件生成测试用例草稿（仍需人工审阅后冻结）。

    有 ``runtime.start_command`` + ``base_url`` 时，为有 HTTP 路径的需求生成 http 用例；
    有 ``test_command`` 时，其余需求合并到一个命令用例；否则逐条生成人工核验项。
    """
    normalized = normalize_spec(spec)
    config = _runtime_config(runtime)
    cases: list[dict[str, Any]] = []
    remaining: list[str] = []
    can_http = "start_command" in config and "base_url" in config
    for requirement in normalized["requirements"]:
        req_id = requirement["id"]
        text = f"{requirement['description']} {requirement['acceptance']}"
        path = config.get("http_paths", {}).get(req_id)
        if path is None:
            match = _GET_HINT.search(text)
            path = match.group(1) if match else None
        if can_http and path:
            case_id = f"TC-{len(cases) + 1:03d}"
            fields = config.get("required_fields", {}).get(req_id)
            if fields is None:
                hint = _FIELD_HINT.search(text)
                fields = (
                    [item.strip() for item in re.split(r"[、,，/与和]", hint.group(1)) if item.strip()]
                    if hint else []
                )
            cases.append(
                {
                    "id": case_id,
                    "requirement_ids": [req_id],
                    "title": f"{req_id}：{requirement['description']}",
                    "kind": "http",
                    "start_command": list(config["start_command"]),
                    "url": f"{config['base_url']}{path}",
                    "method": "GET",
                    "expect_status": 200,
                    "expect_json": "array_non_empty",
                    "required_fields": fields,
                }
            )
        else:
            remaining.append(req_id)
    if remaining and "test_command" in config:
        cases.append(
            {
                "id": f"TC-{len(cases) + 1:03d}",
                "requirement_ids": remaining,
                "title": "运行独立验收测试",
                "kind": "command",
                "command": list(config["test_command"]),
            }
        )
    elif remaining:
        for req_id in remaining:
            requirement = next(row for row in normalized["requirements"] if row["id"] == req_id)
            cases.append(
                {
                    "id": f"TC-{len(cases) + 1:03d}",
                    "requirement_ids": [req_id],
                    "title": f"{req_id}：{requirement['description']}",
                    "kind": "manual",
                    "instructions": f"人工核验：{requirement['acceptance']}",
                }
            )
    return cases


def render_test_markdown(matrix: dict[str, Any], spec: dict[str, Any]) -> str:
    """渲染冻结的 ``test.md``（测试矩阵与边界用例说明）。"""
    normalized = normalize_spec(spec)
    lines = [
        "# 测试矩阵（冻结）",
        "",
        f"- 规格：`{matrix['spec_ref']['spec_id']}`（`{matrix['spec_ref']['spec_hash']}`）",
        f"- 测试矩阵哈希：`{matrix['matrix_hash']}`",
        f"- 审批人：{matrix['approved_by']}",
        "- 说明：本文件与 `test_matrix.json` 一同冻结；实现阶段改动测试或矩阵须重新审批。",
    ]
    if matrix.get("notes"):
        lines += ["", matrix["notes"]]
    lines += [
        "",
        "## 验收用例",
        "",
        "| 用例 | 关联需求 | 类型 | 场景 | 执行方式与预期 |",
        "|---|---|---|---|---|",
    ]
    kind_labels = {"command": "命令", "http": "HTTP", "manual": "人工"}
    for case in matrix["cases"]:
        refs = "、".join(case["requirement_ids"])
        if case["kind"] == "command":
            detail = f"`{' '.join(case['command'])}`（超时 {case['timeout_seconds']}s，退出码 0）"
        elif case["kind"] == "http":
            detail = (
                f"`{case['method']} {case['url']}` → {case['expect_status']}；"
                f"JSON={case['expect_json']}；必需字段：{('、'.join(case['required_fields']) or '—')}；"
                f"启动：`{' '.join(case['start_command'])}`"
            )
        else:
            detail = case["instructions"]
        title = case["title"].replace("|", "\\|")
        lines.append(f"| {case['id']} | {refs} | {kind_labels[case['kind']]} | {title} | {detail} |")
    frozen = matrix.get("frozen_files", {})
    if frozen:
        lines += ["", "## 冻结文件", "", "| 路径 | SHA-256 |", "|---|---|"]
        lines += [f"| `{path}` | `{digest}` |" for path, digest in sorted(frozen.items())]
    else:
        lines += ["", "## 冻结文件", "", "（本矩阵未额外冻结交付目录内的测试文件。）"]
    lines += ["", f"规格标题：{normalized['title']}"]
    return "\n".join(lines) + "\n"
