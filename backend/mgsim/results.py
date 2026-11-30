"""引擎无关的计算结果结构。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from .validate import Issue


class BusResult(BaseModel):
    energized: bool
    vm_pu: Optional[float] = None
    va_deg: Optional[float] = None
    v_kv: Optional[float] = None
    deviation_pct: Optional[float] = None
    violation: bool = False


class BranchResult(BaseModel):
    kind: str  # line | trafo
    energized: bool
    loading_percent: Optional[float] = None
    i_ka: Optional[float] = None  # 线路取两端较大值，变压器取高压侧
    p_from_mw: Optional[float] = None
    q_from_mvar: Optional[float] = None
    p_to_mw: Optional[float] = None
    q_to_mvar: Optional[float] = None
    pl_mw: Optional[float] = None
    violation: bool = False


class InjectionResult(BaseModel):
    """电源类为注入电网为正；负荷为吸收为正；外部电网为下网（流入本站）为正。"""

    kind: str
    energized: bool
    p_mw: Optional[float] = None
    q_mvar: Optional[float] = None
    s_loading_percent: Optional[float] = None


class IslandResult(BaseModel):
    index: int
    mode: str
    buses: list[str]
    converged: bool
    forming: list[str] = Field(default_factory=list)
    f_hz: Optional[float] = None
    delta_f_hz: Optional[float] = None
    p_load_mw: float = 0.0
    p_gen_mw: float = 0.0
    p_grid_mw: float = 0.0
    losses_mw: Optional[float] = None


class LoadflowResult(BaseModel):
    engine: str
    engine_version: str
    converged: bool
    islands: list[IslandResult] = Field(default_factory=list)
    buses: dict[str, BusResult] = Field(default_factory=dict)
    branches: dict[str, BranchResult] = Field(default_factory=dict)
    injections: dict[str, InjectionResult] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)


class ScValue(BaseModel):
    ikss_ka: Optional[float] = None
    ip_ka: Optional[float] = None
    ith_ka: Optional[float] = None


class BusScResult(BaseModel):
    island: int
    vn_kv: float
    method: str  # iec60909 | estimate | none
    # values[故障类型][max|min]
    values: dict[str, dict[str, ScValue]] = Field(default_factory=dict)
    earth_ic_a: Optional[float] = None  # 非有效接地系统的单相接地电容电流
    earth_ir_a: Optional[float] = None  # 电阻接地系统的单相接地电流电阻分量


class ShortCircuitResult(BaseModel):
    engine: str
    engine_version: str
    standard: str
    buses: dict[str, BusScResult] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
