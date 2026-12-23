"""加载并规范化设计规格（原生 ``DesignSpecification`` 或契约 0.1 JSON）。

交付层只读规格契约，不导入编排层或需求层内部对象；本模块给出独立验收所需的
稳定视图：规格标识、内容哈希、需求列表、模块、接口与约束。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .common import content_hash

IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
PRIORITIES = {"Must", "Should", "Could"}


class SpecError(ValueError):
    """设计规格不满足交付层最低要求。"""


def _text(value: Any, label: str, error: type[Exception] = SpecError) -> str:
    if not isinstance(value, str) or not value.strip():
        raise error(f"{label}不能为空")
    return value.strip()


def _normalize_requirements(rows: Any) -> list[dict[str, str]]:
    if not isinstance(rows, list) or not rows:
        raise SpecError("设计规格缺少非空 requirements")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise SpecError(f"requirements[{index}] 必须是对象")
        req_id = _text(row.get("id"), f"requirements[{index}].id")
        if not IDENTIFIER.fullmatch(req_id):
            raise SpecError(f"需求编号格式错误：{req_id!r}")
        if req_id in seen:
            raise SpecError(f"需求编号重复：{req_id}")
        seen.add(req_id)
        priority = row.get("priority")
        if priority not in PRIORITIES:
            raise SpecError(f"{req_id} 的 priority 必须是 Must/Should/Could")
        result.append(
            {
                "id": req_id,
                "priority": priority,
                "description": _text(row.get("description"), f"{req_id}.description"),
                "acceptance": _text(row.get("acceptance"), f"{req_id}.acceptance"),
            }
        )
    return result


def _normalize_modules(rows: Any, requirement_ids: set[str]) -> list[dict[str, Any]]:
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise SpecError("modules 必须是数组")
    modules: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise SpecError(f"modules[{index}] 必须是对象")
        module_id = _text(row.get("id"), f"modules[{index}].id")
        if not IDENTIFIER.fullmatch(module_id):
            raise SpecError(f"模块编号格式错误：{module_id!r}")
        if module_id in seen:
            raise SpecError(f"模块编号重复：{module_id}")
        seen.add(module_id)
        refs = row.get("requirement_ids", [])
        if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
            raise SpecError(f"{module_id} 的 requirement_ids 必须是字符串数组")
        unknown = sorted(set(refs) - requirement_ids)
        if unknown:
            raise SpecError(f"{module_id} 引用了不存在的需求：{unknown}")
        modules.append({"id": module_id, "requirement_ids": list(refs)})
    return modules


def _normalize_interfaces(rows: Any, module_ids: set[str]) -> list[dict[str, Any]]:
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise SpecError("interfaces 必须是数组")
    interfaces: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise SpecError(f"interfaces[{index}] 必须是对象")
        interface_id = _text(row.get("id"), f"interfaces[{index}].id")
        contract = _text(row.get("contract"), f"{interface_id}.contract")
        modules = [row.get("source_module"), row.get("target_module")]
        modules += [row.get("consumer"), row.get("provider")]
        interfaces.append({
            "id": interface_id,
            "name": row.get("name", ""),
            "contract": contract,
            "modules": [item for item in modules if isinstance(item, str) and item],
        })
    return interfaces


def normalize_spec(data: Any) -> dict[str, Any]:
    """把原生规格或契约 0.1 规范化为交付层只读视图（含 ``spec_hash``）。"""
    if not isinstance(data, dict):
        raise SpecError("设计规格根节点必须是 JSON 对象")
    if "project" in data and "spec" in data:
        project, meta = data.get("project"), data.get("spec")
        if not isinstance(project, dict) or not isinstance(meta, dict):
            raise SpecError("契约规格缺少 project 或 spec 对象")
        project_id = _text(project.get("project_id"), "project.project_id")
        project_name = _text(project.get("project_name"), "project.project_name")
        spec_id = _text(meta.get("spec_id"), "spec.spec_id")
        title = _text(meta.get("title"), "spec.title")
        requirements = _normalize_requirements(data.get("requirements"))
        requirement_ids = {row["id"] for row in requirements}
        modules = _normalize_modules(data.get("modules"), requirement_ids)
        interfaces = _normalize_interfaces(data.get("interfaces"), {row["id"] for row in modules})
        constraints = data.get("constraints", [])
        if not isinstance(constraints, list):
            raise SpecError("constraints 必须是数组")
        return {
            "format": "contract-0.1",
            "project_id": project_id,
            "project_name": project_name,
            "spec_id": spec_id,
            "title": title,
            "overview": (data.get("extensions") or {}).get("overview", ""),
            "requirements": requirements,
            "modules": modules,
            "interfaces": interfaces,
            "constraints": [item for item in constraints if isinstance(item, str)],
            "assumptions": [item for item in data.get("assumptions", []) if isinstance(item, str)],
            "spec_hash": content_hash(data),
        }

    title = _text(data.get("title"), "title")
    requirements = _normalize_requirements(data.get("requirements"))
    requirement_ids = {row["id"] for row in requirements}
    modules = _normalize_modules(data.get("modules"), requirement_ids)
    interfaces = _normalize_interfaces(data.get("interfaces"), {row["id"] for row in modules})
    overview = data.get("overview", "")
    if not isinstance(overview, str):
        raise SpecError("overview 必须是字符串")
    digest = content_hash(data)
    spec_id = data.get("spec_id")
    if not isinstance(spec_id, str) or not spec_id.strip():
        spec_id = "DS-" + digest.split(":")[1][:16]
    return {
        "format": "design-specification",
        "project_id": data.get("project_id") or spec_id,
        "project_name": title,
        "spec_id": spec_id.strip(),
        "title": title,
        "overview": overview,
        "requirements": requirements,
        "modules": modules,
        "interfaces": interfaces,
        "constraints": [item for item in data.get("constraints", []) if isinstance(item, str)],
        "assumptions": [item for item in data.get("assumptions", []) if isinstance(item, str)],
        "spec_hash": digest,
    }


def read_spec(path: str | Path) -> dict[str, Any]:
    """读取规格 JSON 原始对象并完成最低校验（不改变字段，供冻结包保存原文）。"""
    source = Path(path)
    if not source.is_file():
        raise SpecError(f"找不到设计规格文件：{source}")
    try:
        data = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise SpecError(f"设计规格不是有效 JSON：{exc}") from exc
    normalize_spec(data)
    return data


def load_spec(path: str | Path) -> dict[str, Any]:
    """读取并返回规范化后的规格视图。"""
    return normalize_spec(read_spec(path))


def render_spec_markdown(normalized: dict[str, Any]) -> str:
    """把规范化规格渲染为冻结的 ``spec.md``。"""
    lines = [
        f"# 设计规格：{normalized['title']}",
        "",
        f"- 规格编号：`{normalized['spec_id']}`",
        f"- 规格内容哈希：`{normalized['spec_hash']}`",
        f"- 项目：{normalized['project_name']}",
    ]
    if normalized.get("overview"):
        lines += ["", "## 概述", "", normalized["overview"]]
    lines += [
        "",
        "## 需求与验收条件",
        "",
        "| 编号 | 优先级 | 需求描述 | 验收条件 |",
        "|---|---|---|---|",
    ]
    for row in normalized["requirements"]:
        lines.append(
            f"| {row['id']} | {row['priority']} | {row['description']} | {row['acceptance']} |"
        )
    if normalized["modules"]:
        lines += ["", "## 模块", ""]
        for module in normalized["modules"]:
            refs = "、".join(module["requirement_ids"]) or "—"
            lines.append(f"- `{module['id']}`：承接 {refs}")
    if normalized["interfaces"]:
        lines += ["", "## 接口", ""]
        for interface in normalized["interfaces"]:
            modules = "、".join(interface["modules"]) or "—"
            lines.append(f"- `{interface['id']}`（{modules}）：{interface['contract']}")
    if normalized["constraints"]:
        lines += ["", "## 约束", ""]
        lines += [f"- {item}" for item in normalized["constraints"]]
    if normalized["assumptions"]:
        lines += ["", "## 假设", ""]
        lines += [f"- {item}" for item in normalized["assumptions"]]
    return "\n".join(lines) + "\n"
