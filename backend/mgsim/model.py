"""规范数据模型（canonical model），与计算引擎无关。

约定
----
- 功率单位 MW / Mvar / MVA，电压 kV，电流 kA，阻抗 Ω，长度 km。
- 电源类元件（sgen / storage / syncgen）功率为正表示向电网注入；
  储能 p_mw > 0 为放电，< 0 为充电。负荷功率为正表示吸收。
- 元件的母线引用允许为空（尚未接线），由拓扑校验报错，而不是在建模时拒绝。
- P0 阶段采用"母线 + 母联开关"的简化模型；完整的节点-开关模型在 P1 引入。
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

SCHEMA_VERSION = "0.1"


class Base(BaseModel):
    model_config = {"extra": "forbid"}


class VoltageLimit(Base):
    """电压偏差限值，按标称电压区间配置。"""

    vn_min_kv: float
    vn_max_kv: float
    lower_pct: float
    upper_pct: float
    basis: str = ""


def default_voltage_limits() -> list[VoltageLimit]:
    # 20 kV 及以下三相 ±7 %：GB/T 12325-2008。
    # 35 kV 及以上该标准规定"正、负偏差绝对值之和不超过 10 %"，
    # 具体上下限需按项目确定，这里的 ±5 % 只是默认假设，可在项目定义中修改。
    return [
        VoltageLimit(vn_min_kv=0, vn_max_kv=20, lower_pct=-7, upper_pct=7,
                     basis="GB/T 12325-2008，20 kV 及以下三相"),
        VoltageLimit(vn_min_kv=20, vn_max_kv=1000, lower_pct=-5, upper_pct=5,
                     basis="默认假设（GB/T 12325-2008 仅规定正负偏差绝对值之和 ≤ 10 %）"),
    ]


class ProjectMeta(Base):
    name: str = "未命名项目"
    standard: Literal["CN", "IEC"] = "CN"
    f_hz: float = 50.0
    sn_base_mva: float = Field(100.0, gt=0, description="标幺值功率基准 Sb")
    voltage_limits: list[VoltageLimit] = Field(default_factory=default_voltage_limits)
    max_loading_percent: float = 100.0
    notes: str = ""


class Element(Base):
    id: str
    name: str = ""
    in_service: bool = True
    # 单线图坐标
    x: float = 0.0
    y: float = 0.0
    rot: Literal[0, 90] = Field(0, description="符号方向：0 竖向（端子在上下），90 横向（端子在左右）")


class Bus(Element):
    vn_kv: float = Field(gt=0)
    width: float = 240.0


class ExternalGrid(Element):
    bus: Optional[str] = None
    vm_pu: float = 1.0
    va_deg: float = 0.0
    sk_max_mva: Optional[float] = Field(None, description="最大方式三相短路容量")
    sk_min_mva: Optional[float] = Field(None, description="最小方式三相短路容量")
    rx_max: Optional[float] = None
    rx_min: Optional[float] = None


class Line(Element):
    from_bus: Optional[str] = None
    to_bus: Optional[str] = None
    length_km: float = Field(1.0, gt=0)
    r_ohm_per_km: float = Field(0.1, ge=0)
    x_ohm_per_km: float = Field(0.1, ge=0)
    c_nf_per_km: float = Field(0.0, ge=0)
    max_i_ka: float = Field(0.4, gt=0)
    parallel: int = Field(1, ge=1)


class Transformer2W(Element):
    hv_bus: Optional[str] = None
    lv_bus: Optional[str] = None
    sn_mva: float = Field(gt=0)
    vn_hv_kv: float = Field(gt=0)
    vn_lv_kv: float = Field(gt=0)
    vk_percent: float = Field(gt=0)
    vkr_percent: float = Field(0.5, ge=0)
    pfe_kw: float = Field(0.0, ge=0)
    i0_percent: float = Field(0.0, ge=0)
    vector_group: str = "Dyn11"
    tap_side: Literal["hv", "lv"] = "hv"
    tap_pos: int = 0
    tap_neutral: int = 0
    tap_min: int = 0
    tap_max: int = 0
    tap_step_percent: float = 0.0


class Load(Element):
    bus: Optional[str] = None
    p_mw: float = 0.0
    q_mvar: float = 0.0


class StaticGen(Element):
    """跟网型逆变电源（光伏、风电）。"""

    bus: Optional[str] = None
    kind: Literal["pv", "wind", "other"] = "pv"
    p_mw: float = 0.0
    q_mvar: float = 0.0
    sn_mva: float = Field(1.0, gt=0)
    k_fault: Optional[float] = Field(None, description="故障电流倍数（厂家数据），短路计算用")


class Storage(Element):
    bus: Optional[str] = None
    control: Literal["gfl", "gfm"] = "gfl"
    p_mw: float = Field(0.0, description=">0 放电，<0 充电；构网且孤岛时为下垂设定值")
    q_mvar: float = Field(0.0, description="跟网模式的无功设定")
    sn_mva: float = Field(1.0, gt=0)
    e_mwh: float = Field(2.0, ge=0)
    soc_percent: float = Field(50.0, ge=0, le=100)
    vm_pu: float = Field(1.0, description="构网模式的电压设定")
    droop_percent: float = Field(1.0, gt=0, description="有功-频率下垂：额定功率对应的频率偏差占额定频率百分比")
    k_fault: Optional[float] = Field(None, description="限流倍数（厂家数据），短路计算用")


class SyncGen(Element):
    bus: Optional[str] = None
    p_mw: float = 0.0
    vm_pu: float = 1.0
    sn_mva: float = Field(1.0, gt=0)
    droop_percent: float = Field(4.0, gt=0)


class Switch(Element):
    """母线间开关（母联、分段、并网点断路器）。"""

    bus_a: Optional[str] = None
    bus_b: Optional[str] = None
    closed: bool = True


class NetworkModel(Base):
    schema_version: str = SCHEMA_VERSION
    meta: ProjectMeta = Field(default_factory=ProjectMeta)
    buses: list[Bus] = Field(default_factory=list)
    ext_grids: list[ExternalGrid] = Field(default_factory=list)
    lines: list[Line] = Field(default_factory=list)
    trafos: list[Transformer2W] = Field(default_factory=list)
    loads: list[Load] = Field(default_factory=list)
    sgens: list[StaticGen] = Field(default_factory=list)
    storages: list[Storage] = Field(default_factory=list)
    syncgens: list[SyncGen] = Field(default_factory=list)
    switches: list[Switch] = Field(default_factory=list)

    def all_elements(self) -> list[Element]:
        out: list[Element] = []
        for coll in (self.buses, self.ext_grids, self.lines, self.trafos, self.loads,
                     self.sgens, self.storages, self.syncgens, self.switches):
            out.extend(coll)
        return out
