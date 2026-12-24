"""FastAPI 后端：三主线一条龙流程的 HTTP 服务。

端点：
- ``POST /api/flows``           创建流程（提交想法）
- ``GET  /api/flows``           列出所有流程
- ``GET  /api/flows/{id}``      流程完整状态
- ``POST /api/flows/{id}/advance``   执行当前阶段
- ``POST /api/flows/{id}/approve``   批准当前阶段产物
- ``POST /api/flows/{id}/edit``      编辑产物后批准
- ``POST /api/flows/{id}/reject``    驳回当前阶段
- ``POST /api/flows/{id}/target``    设置/清空交付目录
- ``GET  /``                    托管前端单页

运行：:

    python -m se_agent.flow.server        # 或 uvicorn se_agent.flow.server:app
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from uvicorn import run as uvicorn_run

from se_agent.flow.flow_engine import FlowEngine
from se_agent.flow.flow_store import FlowError, FlowStore

_ROOT = Path(__file__).resolve().parents[3]  # 仓库根
DATA_DIR = os.environ.get("SE_AGENT_DATA_DIR", str(_ROOT / "data"))
MODE = os.environ.get("SE_AGENT_MODE", "deepseek")

app = FastAPI(title="Crucible · 从想法到交付", version="0.1.0")

# 单例：流程存储 + 引擎。
_store = FlowStore(Path(DATA_DIR) / "flow.sqlite3")
_engine = FlowEngine(_store, data_dir=DATA_DIR, mode=MODE)


# -- 请求体 ---------------------------------------------------------------

class CreateFlowBody(BaseModel):
    idea: str = Field(..., min_length=1, max_length=10_000)
    name: str = ""
    target_dir: str = ""


class TargetBody(BaseModel):
    target_dir: str = ""


class ApproveBody(BaseModel):
    reviewer: str = ""
    comment: str = ""


class EditBody(BaseModel):
    artifact: dict[str, Any]
    reviewer: str = ""
    comment: str = ""


class RejectBody(BaseModel):
    reviewer: str = ""
    comment: str = ""


# -- 异常处理 -------------------------------------------------------------

@app.exception_handler(FlowError)
async def _flow_error_handler(_, exc: FlowError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


def _wrap(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except FlowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# -- 端点 -----------------------------------------------------------------

@app.post("/api/flows")
def create_flow(body: CreateFlowBody):
    flow = _store.create_flow(body.idea, name=body.name, target_dir=body.target_dir)
    return flow


@app.post("/api/flows/{flow_id}/target")
def set_target(flow_id: str, body: TargetBody):
    return _wrap(_store.set_target_dir, flow_id, body.target_dir)


@app.get("/api/flows")
def list_flows():
    return _store.list_flows()


@app.get("/api/flows/{flow_id}")
def get_flow(flow_id: str):
    return _wrap(_engine.status, flow_id)


@app.post("/api/flows/{flow_id}/advance")
def advance(flow_id: str):
    return _wrap(_engine.advance, flow_id)


@app.post("/api/flows/{flow_id}/approve")
def approve(flow_id: str, body: ApproveBody):
    return _wrap(_engine.approve, flow_id, reviewer=body.reviewer, comment=body.comment)


@app.post("/api/flows/{flow_id}/edit")
def edit(flow_id: str, body: EditBody):
    return _wrap(
        _engine.edit, flow_id, body.artifact, reviewer=body.reviewer, comment=body.comment
    )


@app.post("/api/flows/{flow_id}/reject")
def reject(flow_id: str, body: RejectBody):
    return _wrap(_engine.reject, flow_id, reviewer=body.reviewer, comment=body.comment)


# -- 前端静态页面 ---------------------------------------------------------

_FRONTEND = Path(__file__).resolve().parent / "static"


@app.get("/")
def index():
    return FileResponse(_FRONTEND / "index.html")


if _FRONTEND.is_dir():
    app.mount("/static", StaticFiles(directory=_FRONTEND), name="static")


def main() -> None:
    uvicorn_run("se_agent.flow.server:app", host="127.0.0.1", port=8511, reload=False)


if __name__ == "__main__":
    main()
