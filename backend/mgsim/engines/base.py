"""引擎适配层接口。前端按 capabilities() 的声明启用或置灰功能。"""
from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel, Field

from ..model import NetworkModel
from ..results import LoadflowResult, ShortCircuitResult


class EngineUnavailable(RuntimeError):
    pass


class Capabilities(BaseModel):
    name: str
    label: str
    available: bool
    version: str = ""
    reason: str = ""
    loadflow: bool = False
    loadflow_islanded: bool = False
    loadflow_unbalanced: bool = False
    shortcircuit_iec60909: bool = False
    shortcircuit_complete: bool = False
    timeseries: bool = False
    protection_models: bool = False
    notes: list[str] = Field(default_factory=list)


class EngineAdapter(ABC):
    name: str

    @abstractmethod
    def capabilities(self) -> Capabilities: ...

    @abstractmethod
    def run_loadflow(self, model: NetworkModel) -> LoadflowResult: ...

    def run_shortcircuit(self, model: NetworkModel) -> ShortCircuitResult:
        raise EngineUnavailable(f"{self.name} 尚不支持短路计算")
