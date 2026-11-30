"""PowerFactory 2024 适配器（P1 实现）。

P0 只做可用性探测，供前端显示引擎状态。模型推送、漂移检测与结果回读在 P1 实现，
且必须在装有 PowerFactory 2024 及授权的 Windows 机器上开发和验证。
"""
from __future__ import annotations

from ..model import NetworkModel
from ..results import LoadflowResult
from .base import Capabilities, EngineAdapter, EngineUnavailable


class PowerFactoryAdapter(EngineAdapter):
    name = "powerfactory"

    def capabilities(self) -> Capabilities:
        try:
            import powerfactory  # noqa: F401
            found = True
        except Exception:
            found = False
        return Capabilities(
            name=self.name, label="DIgSILENT PowerFactory 2024", available=False,
            reason=("已检测到 powerfactory 模块，但适配器尚未实现（P1）" if found
                    else "未检测到 powerfactory Python 模块；适配器将在 P1 实现"),
        )

    def run_loadflow(self, model: NetworkModel) -> LoadflowResult:
        raise EngineUnavailable("PowerFactory 适配器尚未实现（计划在 P1 完成）")
