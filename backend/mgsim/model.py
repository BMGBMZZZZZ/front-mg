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

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

SCHEMA_VERSION = "0.5"

Neutral = Literal["solid", "isolated", "resistance", "resonant"]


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


class GroundingRule(Base):
    """各电压等级的设计接地方式。"""

    vn_min_kv: float
    vn_max_kv: float
    mode: Neutral


def default_grounding() -> list[GroundingRule]:
    # 默认假设：110 kV 及以上有效接地，3～66 kV 不接地，1 kV 以下直接接地（TN）。按项目修改。
    return [
        GroundingRule(vn_min_kv=0, vn_max_kv=1, mode="solid"),
        GroundingRule(vn_min_kv=1, vn_max_kv=100, mode="isolated"),
        GroundingRule(vn_min_kv=100, vn_max_kv=1000, mode="solid"),
    ]


class DispatchSettings(Base):
    """电力电量平衡（铜板模型）的调度策略参数。"""

    strategy: Literal["self_consumption", "idle"] = Field(
        "self_consumption", description="self_consumption 自发自用优先（余电充储、缺电放储）；idle 储能不动作")
    p_import_max_mw: Optional[float] = Field(None, ge=0, description="下网功率上限，空为不限")
    p_export_max_mw: Optional[float] = Field(None, ge=0, description="上网功率上限，空为不限，0 为防逆流")
    soc_min_percent: float = Field(10.0, ge=0, le=100)
    soc_max_percent: float = Field(90.0, ge=0, le=100)
    eff_charge: float = Field(0.95, gt=0, le=1)
    eff_discharge: float = Field(0.95, gt=0, le=1)


class ControlSettings(Base):
    """时序潮流的就地控制。open 为开环回放；closed 时元件上启用的控制才生效。"""

    mode: Literal["open", "closed"] = "open"
    vv_dead_pu: float = Field(0.02, ge=0, description="无功-电压特性死区半宽：|U-1| 小于该值时无功为零")
    vv_full_pu: float = Field(0.06, gt=0, description="无功达到上限时的电压偏差 |U-1|")
    max_iter: int = Field(40, ge=5, le=200, description="每个时步控制迭代（潮流重算）次数上限")
    curtail_scope: Literal["local", "coordinated"] = Field(
        "coordinated", description="local 各电源只看自身母线电压；coordinated 对越限最严重母线灵敏度显著的电源等比例限发")


class ProjectMeta(Base):
    name: str = "未命名项目"
    standard: Literal["CN", "IEC"] = "CN"
    f_hz: float = 50.0
    sn_base_mva: float = Field(100.0, gt=0, description="标幺值功率基准 Sb")
    voltage_limits: list[VoltageLimit] = Field(default_factory=default_voltage_limits)
    max_loading_percent: float = 100.0
    grounding: list[GroundingRule] = Field(default_factory=default_grounding)
    lv_tol_percent: Literal[6, 10] = Field(
        10, description="低压系统电压容差，决定 IEC 60909 电压系数 cmax：6 % -> 1.05，10 % -> 1.10")
    sc_tk_s: float = Field(1.0, gt=0, description="短路持续时间，用于热等效电流 Ith")
    dispatch: DispatchSettings = Field(default_factory=DispatchSettings)
    ts_step_min: Literal[15, 60] = Field(15, description="时序计算步长")
    ts_days: Optional[int] = Field(None, ge=1, le=366, description="仿真天数；空则取最长曲线的长度")
    ts_control: ControlSettings = Field(default_factory=ControlSettings)
    ts_store_series: bool = Field(True, description="保留逐母线电压、逐支路负载率的全时段序列")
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
    kind: Literal["busbar", "node"] = Field("busbar", description="busbar 母线；node 连接点（间隔内节点）")
    width: float = 240.0


class ExternalGrid(Element):
    bus: Optional[str] = None
    vm_pu: float = 1.0
    va_deg: float = 0.0
    sk_max_mva: Optional[float] = Field(None, description="最大方式三相短路容量")
    sk_min_mva: Optional[float] = Field(None, description="最小方式三相短路容量")
    rx_max: Optional[float] = None
    rx_min: Optional[float] = None
    x0x_max: Optional[float] = Field(None, description="X0/X1（最大方式）")
    r0x0_max: Optional[float] = None
    x0x_min: Optional[float] = None
    r0x0_min: Optional[float] = None


class Line(Element):
    from_bus: Optional[str] = None
    to_bus: Optional[str] = None
    length_km: float = Field(1.0, gt=0)
    r_ohm_per_km: float = Field(0.1, ge=0)
    x_ohm_per_km: float = Field(0.1, ge=0)
    c_nf_per_km: float = Field(0.0, ge=0)
    max_i_ka: float = Field(0.4, gt=0)
    parallel: int = Field(1, ge=1)
    r0_ohm_per_km: Optional[float] = Field(None, ge=0)
    x0_ohm_per_km: Optional[float] = Field(None, ge=0)
    c0_nf_per_km: Optional[float] = Field(None, ge=0)
    endtemp_degree: float = Field(160.0, description="短路终了导体温度，最小短路电流计算用")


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
    vk0_percent: Optional[float] = Field(None, description="零序短路阻抗，缺省取 uk")
    vkr0_percent: Optional[float] = None
    mag0_percent: float = Field(100.0, description="零序励磁阻抗与零序短路阻抗之比")
    si0_hv_partial: float = Field(0.9, ge=0, le=1)
    hv_neutral: Neutral = Field("solid", description="高压侧中性点（仅 YN 联结有效）")
    lv_neutral: Neutral = Field("solid", description="低压侧中性点（仅 yn/zn 联结有效）")
    neutral_r_ohm: Optional[float] = Field(None, gt=0, description="中性点电阻（电阻接地时）")
    oltc: bool = Field(False, description="有载调压：时序闭环控制中自动调档，控制低压侧母线电压")
    oltc_vm_pu: float = Field(1.0, gt=0, description="有载调压电压整定值")
    oltc_band_pu: float = Field(0.015, gt=0, description="有载调压死区半宽，应大于半个分接头级差")


class Load(Element):
    bus: Optional[str] = None
    p_mw: float = 0.0
    q_mvar: float = 0.0
    profile: Optional[str] = Field(None, description="时序曲线；各时刻功率 = 设定值 × 曲线值（功率因数不变）")


class StaticGen(Element):
    """跟网型逆变电源（光伏、风电）。"""

    bus: Optional[str] = None
    kind: Literal["pv", "wind", "other"] = "pv"
    p_mw: float = 0.0
    q_mvar: float = 0.0
    sn_mva: float = Field(1.0, gt=0)
    k_fault: Optional[float] = Field(None, description="故障电流倍数（厂家数据），短路计算用")
    profile: Optional[str] = Field(None, description="时序曲线；各时刻可发功率 = 设定值 × 曲线值")
    q_mode: Literal["fixed", "volt_var"] = Field("fixed", description="fixed 定无功；volt_var 无功-电压下垂 Q(U)")
    q_max_pct: float = Field(33.0, ge=0, le=100, description="无功上限占额定容量百分比（33 % 约对应功率因数 0.95）")
    curtail_on_ov: bool = Field(False, description="过电压限发：并网母线电压超上限时降低有功")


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
    q_mode: Literal["fixed", "volt_var"] = Field("fixed", description="仅跟网型：volt_var 为无功-电压下垂 Q(U)")
    q_max_pct: float = Field(33.0, ge=0, le=100)


class SyncGen(Element):
    bus: Optional[str] = None
    p_mw: float = 0.0
    vm_pu: float = 1.0
    sn_mva: float = Field(1.0, gt=0)
    droop_percent: float = Field(4.0, gt=0)
    xdss_pu: float = Field(0.2, gt=0, description="超瞬态电抗 xd″")
    rdss_ohm: float = Field(0.0, ge=0)
    cos_phi: float = Field(0.8, gt=0, le=1)


class Switch(Element):
    """母线间开关（母联、分段、并网点断路器）。"""

    bus_a: Optional[str] = None
    bus_b: Optional[str] = None
    closed: bool = True
    type: Literal["CB", "DS", "LBS"] = Field("CB", description="CB 断路器；DS 隔离开关；LBS 负荷开关")
    ik_break_ka: Optional[float] = Field(None, gt=0, description="额定短路开断电流")
    ip_make_ka: Optional[float] = Field(None, gt=0, description="额定短路关合电流（峰值）")


class GroundingDevice(Element):
    """接在母线上的接地装置：接地变压器配电阻或消弧线圈。"""

    bus: Optional[str] = None
    mode: Literal["resistance", "resonant"] = "resistance"
    r_ohm: Optional[float] = Field(None, gt=0, description="接地电阻")


class Compensator(Element):
    """并联无功补偿：分组投切的电容器/电抗器，或连续调节的 SVG。"""

    bus: Optional[str] = None
    kind: Literal["capacitor", "reactor", "svg"] = "capacitor"
    q_mvar: float = Field(1.0, gt=0, description="电容器/电抗器为每组额定容量（额定电压下）；SVG 为额定容量 ±")
    steps_max: int = Field(1, ge=1, description="组数（电容器/电抗器）")
    steps_on: int = Field(0, ge=0, description="已投组数")
    auto: bool = Field(False, description="时序闭环控制中按母线电压自动投切（电容器/电抗器）")
    vm_low_pu: float = Field(0.97, description="自动投切电压下限：低于则投电容或切电抗")
    vm_high_pu: float = Field(1.05, description="自动投切电压上限：高于则切电容或投电抗")
    vm_pu: float = Field(1.0, gt=0, description="SVG 电压整定值；SVG 在全部潮流计算中按定电压（受容量限制）处理")


# 运行方式可覆盖的字段（运行量），其余为设备固有参数
SCENARIO_FIELDS = {"in_service", "closed", "p_mw", "q_mvar", "tap_pos", "vm_pu",
                   "hv_neutral", "lv_neutral", "control", "steps_on"}


class Scenario(Base):
    """运行方式：全部元件运行量的快照。"""

    id: str
    name: str = ""
    state: dict[str, dict[str, Any]] = Field(default_factory=dict)


class Profile(Base):
    """时序曲线，标幺值（相对所挂元件的功率设定值）。长度不足仿真时长时循环使用。"""

    id: str
    name: str = ""
    kind: Literal["load", "pv", "wind", "other"] = "load"
    step_min: Literal[15, 60] = 15
    values: list[float] = Field(default_factory=list)
    note: str = ""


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
    grounding_devices: list[GroundingDevice] = Field(default_factory=list)
    compensators: list[Compensator] = Field(default_factory=list)
    scenarios: list[Scenario] = Field(default_factory=list)
    profiles: list[Profile] = Field(default_factory=list)

    def all_elements(self) -> list[Element]:
        out: list[Element] = []
        for coll in (self.buses, self.ext_grids, self.lines, self.trafos, self.loads, self.sgens,
                     self.storages, self.syncgens, self.switches, self.grounding_devices,
                     self.compensators):
            out.extend(coll)
        return out

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """当前全部元件的运行量。"""
        return {e.id: {f: getattr(e, f) for f in SCENARIO_FIELDS if f in type(e).model_fields}
                for e in self.all_elements()}

    def with_state(self, state: dict[str, dict[str, Any]]) -> "NetworkModel":
        """返回套用运行方式后的副本。只接受 SCENARIO_FIELDS 中的字段，其余忽略。"""
        m = self.model_copy(deep=True)
        for e in m.all_elements():
            for f, v in state.get(e.id, {}).items():
                if f in SCENARIO_FIELDS and f in type(e).model_fields:
                    setattr(e, f, v)
        return NetworkModel.model_validate(m.model_dump())
