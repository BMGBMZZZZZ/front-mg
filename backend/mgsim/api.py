"""本机计算服务。启动：uvicorn mgsim.api:app --port 8000"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, jobs, storage, typical_values
from .balance import BalanceResult, run_balance, typical_profiles
from .timeseries import run_timeseries
from .analysis import BatchResult, N1Result, run_batch, run_n1
from .grounding import Zone, analyse_grounding
from .engines import ENGINES, EngineUnavailable
from .examples import EXAMPLES
from .model import NetworkModel
from .results import LoadflowResult, ShortCircuitResult
from .validate import Issue, has_errors, validate_model

app = FastAPI(title="front-mg 计算服务", version=__version__)


class LoadflowRequest(BaseModel):
    model: NetworkModel
    engine: str = "pandapower"


class LoadflowResponse(BaseModel):
    ran: bool
    validation: list[Issue]
    result: LoadflowResult | None = None


@app.get("/api/engines")
def engines():
    return [e.capabilities() for e in ENGINES.values()]


@app.get("/api/schema")
def schema():
    return NetworkModel.model_json_schema()


@app.get("/api/examples")
def examples():
    return list(EXAMPLES)


@app.get("/api/examples/{name}", response_model=NetworkModel)
def example(name: str):
    if name not in EXAMPLES:
        raise HTTPException(404, "示例不存在")
    return EXAMPLES[name]()


@app.post("/api/validate", response_model=list[Issue])
def validate(model: NetworkModel):
    return validate_model(model)


@app.post("/api/loadflow", response_model=LoadflowResponse)
def loadflow(req: LoadflowRequest):
    engine = ENGINES.get(req.engine)
    if engine is None:
        raise HTTPException(400, f"未知引擎：{req.engine}")
    issues = validate_model(req.model)
    if has_errors(issues):
        return LoadflowResponse(ran=False, validation=issues)
    try:
        result = engine.run_loadflow(req.model)
    except EngineUnavailable as exc:
        raise HTTPException(503, str(exc))
    return LoadflowResponse(ran=True, validation=issues, result=result)


class ScResponse(BaseModel):
    ran: bool
    validation: list[Issue]
    result: ShortCircuitResult | None = None
    zones: list[Zone] = []


def _engine(name: str):
    engine = ENGINES.get(name)
    if engine is None:
        raise HTTPException(400, f"未知引擎：{name}")
    return engine


@app.post("/api/shortcircuit", response_model=ScResponse)
def shortcircuit(req: LoadflowRequest):
    engine = _engine(req.engine)
    issues = validate_model(req.model)
    if has_errors(issues):
        return ScResponse(ran=False, validation=issues)
    try:
        result = engine.run_shortcircuit(req.model)
    except EngineUnavailable as exc:
        raise HTTPException(503, str(exc))
    return ScResponse(ran=True, validation=issues, result=result, zones=analyse_grounding(req.model)[0])


@app.post("/api/n1", response_model=N1Result)
def n1(req: LoadflowRequest):
    engine = _engine(req.engine)
    if has_errors(validate_model(req.model)):
        raise HTTPException(422, "模型存在错误，请先通过校验")
    try:
        return run_n1(req.model, engine)
    except EngineUnavailable as exc:
        raise HTTPException(503, str(exc))


@app.post("/api/batch", response_model=BatchResult)
def batch(req: LoadflowRequest):
    try:
        return run_batch(req.model, _engine(req.engine))
    except EngineUnavailable as exc:
        raise HTTPException(503, str(exc))


@app.get("/api/typical-profiles")
def get_typical_profiles(step_min: int = 15):
    if step_min not in (15, 60):
        raise HTTPException(400, "步长只支持 15 或 60 分钟")
    return typical_profiles(step_min)


@app.post("/api/balance", response_model=BalanceResult)
def balance(model: NetworkModel):
    if has_errors(validate_model(model)):
        raise HTTPException(422, "模型存在错误，请先通过校验")
    return run_balance(model).result


@app.post("/api/timeseries")
def timeseries(model: NetworkModel):
    if has_errors(validate_model(model)):
        raise HTTPException(422, "模型存在错误，请先通过校验")
    return {"job": jobs.submit(lambda progress: run_timeseries(model, progress))}


@app.get("/api/jobs/{jid}")
def job(jid: str):
    j = jobs.get(jid)
    if j is None:
        raise HTTPException(404, "任务不存在")
    return j


@app.get("/api/typical-values")
def get_typical_values():
    return typical_values.LIBRARY


@app.get("/api/projects")
def projects():
    return storage.list_projects()


@app.get("/api/projects/{name}", response_model=NetworkModel)
def get_project(name: str):
    try:
        return storage.load_project(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except FileNotFoundError:
        raise HTTPException(404, "工程不存在")


@app.put("/api/projects/{name}")
def put_project(name: str, model: NetworkModel):
    try:
        storage.save_project(name, model)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"saved": name}


_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
