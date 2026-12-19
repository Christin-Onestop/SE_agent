"""校园自习空间查询 · 数据层（MOD-01）。

只读的模拟空间数据，供服务层读取。约束（来自样例规格）：
- 仅模拟数据，不接入真实教务或楼宇系统；
- 至少 3 栋楼、4 个时段、8 条记录，覆盖全部楼宇与时段；
- 每条记录含 id、name、building、hours、source、updated_at 六个字段。

本模块是纯数据 + 纯规则，不读环境、不写文件、不发请求，便于离线测试。
"""

from __future__ import annotations

# 时段固定集合（与规格假设一致），顺序即展示顺序。
HOURS = ["全天", "上午", "下午", "晚间"]

# 来源固定说明，满足 R-005（来源与更新时间对用户可见）。
SOURCE = "模拟数据（教学原型）"
UPDATED_AT = "2026-12-19 18:00"

# 每条记录：id / name / building / hours / source / updated_at。
# 共 10 条，覆盖 3 栋楼与 4 个时段。
_SPACES: list[dict[str, str]] = [
    {"id": "S-001", "name": "逸夫楼一层自习区", "building": "逸夫楼", "hours": "全天",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-002", "name": "逸夫楼二层研讨角", "building": "逸夫楼", "hours": "上午",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-003", "name": "逸夫楼三层阅读室", "building": "逸夫楼", "hours": "下午",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-004", "name": "图书馆一楼大厅", "building": "图书馆", "hours": "全天",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-005", "name": "图书馆二楼自习区", "building": "图书馆", "hours": "上午",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-006", "name": "图书馆三楼报刊区", "building": "图书馆", "hours": "下午",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-007", "name": "图书馆四楼静音区", "building": "图书馆", "hours": "晚间",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-008", "name": "教学楼 B 座一层自习室", "building": "教学楼B座", "hours": "全天",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-009", "name": "教学楼 B 座二层连廊", "building": "教学楼B座", "hours": "晚间",
     "source": SOURCE, "updated_at": UPDATED_AT},
    {"id": "S-010", "name": "教学楼 B 座三层研讨室", "building": "教学楼B座", "hours": "下午",
     "source": SOURCE, "updated_at": UPDATED_AT},
]

# 楼宇固定集合（按首次出现顺序去重）。
BUILDINGS = list(dict.fromkeys(item["building"] for item in _SPACES))


def list_spaces() -> list[dict[str, str]]:
    """返回全部模拟空间的浅拷贝，避免调用方意外修改内置数据。"""
    return [dict(item) for item in _SPACES]


def list_buildings() -> list[str]:
    """返回楼宇固定集合。"""
    return list(BUILDINGS)


def list_hours() -> list[str]:
    """返回时段固定集合。"""
    return list(HOURS)
