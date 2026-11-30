"""内置示例模型。"""
from __future__ import annotations

from .model import (Bus, ExternalGrid, Line, Load, NetworkModel, ProjectMeta,
                    StaticGen, Storage, Switch, Transformer2W)


def demo_110kv() -> NetworkModel:
    """110 kV 单并网点、10 kV 单母分段的源网荷储示例（参数为示意值，非真实工程）。"""
    return NetworkModel(
        meta=ProjectMeta(name="示例-110kV源网荷储微电网"),
        buses=[
            Bus(id="B_PCC", name="110kV 并网点", vn_kv=110, x=260, y=100, width=260),
            Bus(id="B110", name="110kV 母线", vn_kv=110, x=260, y=250, width=260),
            Bus(id="B10_1", name="10kV I 段", vn_kv=10, x=20, y=470, width=500),
            Bus(id="B10_2", name="10kV II 段", vn_kv=10, x=620, y=470, width=560),
            Bus(id="B10_PV", name="光伏汇集母线", vn_kv=10, x=620, y=700, width=240),
            Bus(id="B04", name="0.4kV 母线", vn_kv=0.4, x=20, y=700, width=240),
        ],
        ext_grids=[ExternalGrid(id="GRID", name="系统", bus="B_PCC", x=370, y=10,
                                sk_max_mva=3000, rx_max=0.1)],
        switches=[
            Switch(id="QF_PCC", name="并网点断路器", bus_a="B_PCC", bus_b="B110", x=370, y=160),
            Switch(id="QF_TIE", name="10kV 分段", bus_a="B10_1", bus_b="B10_2", x=548, y=452, rot=90),
        ],
        trafos=[
            Transformer2W(id="T1", name="1 号主变", hv_bus="B110", lv_bus="B10_1", x=300, y=340,
                          sn_mva=50, vn_hv_kv=110, vn_lv_kv=10.5, vk_percent=10.5,
                          vkr_percent=0.4, pfe_kw=30, i0_percent=0.1, vector_group="YNd11",
                          tap_side="hv", tap_min=-8, tap_max=8, tap_step_percent=1.25),
            Transformer2W(id="T2", name="站用变", hv_bus="B10_1", lv_bus="B04", x=60, y=570,
                          sn_mva=2, vn_hv_kv=10.5, vn_lv_kv=0.4, vk_percent=6,
                          vkr_percent=1.0, pfe_kw=2.5, i0_percent=0.3, vector_group="Dyn11"),
        ],
        lines=[Line(id="L_PV", name="光伏集电线", from_bus="B10_2", to_bus="B10_PV", x=660, y=570,
                    length_km=3.0, r_ohm_per_km=0.125, x_ohm_per_km=0.08, c_nf_per_km=300,
                    max_i_ka=1.2, parallel=2)],
        loads=[
            Load(id="LD1", name="工艺负荷 1", bus="B10_1", p_mw=14, q_mvar=4.6, x=300, y=570),
            Load(id="LD2", name="工艺负荷 2", bus="B10_2", p_mw=10, q_mvar=3.3, x=1000, y=570),
            Load(id="LD3", name="站用负荷", bus="B04", p_mw=1.2, q_mvar=0.4, x=60, y=780),
        ],
        sgens=[StaticGen(id="PV1", name="光伏", bus="B10_PV", p_mw=16, q_mvar=0, sn_mva=20,
                         x=660, y=780)],
        storages=[Storage(id="ESS1", name="构网型储能", bus="B10_2", control="gfm", p_mw=0,
                          sn_mva=15, e_mwh=30, droop_percent=1.0, vm_pu=1.04, x=830, y=570)],
    )


EXAMPLES = {"demo_110kv": demo_110kv}
