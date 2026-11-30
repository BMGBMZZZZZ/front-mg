import math

import pytest

from mgsim.analysis import run_batch, run_n1
from mgsim.engines import ENGINES
from mgsim.examples import demo_110kv
from mgsim.grounding import analyse_grounding
from mgsim.model import (Bus, ExternalGrid, GroundingDevice, Line, Load, NetworkModel, ProjectMeta,
                         Storage, StaticGen, Switch, SyncGen, Transformer2W)
from mgsim.validate import validate_model

ENG = ENGINES["pandapower"]


def hand_example(**grid):
    """设计方案 §8 手算例：10 kV 系统 200 MVA，2 MVA 10.5/0.4 kV uk = 6 %，忽略电阻。"""
    return NetworkModel(
        meta=ProjectMeta(lv_tol_percent=6),
        buses=[Bus(id="mv", vn_kv=10), Bus(id="lv", vn_kv=0.4)],
        ext_grids=[ExternalGrid(id="g", bus="mv", sk_max_mva=200, rx_max=1e-4, **grid)],
        trafos=[Transformer2W(id="t", hv_bus="mv", lv_bus="lv", sn_mva=2, vn_hv_kv=10.5, vn_lv_kv=0.4,
                              vk_percent=6, vkr_percent=1e-4, vector_group="Dyn11")],
    )


def test_sc_hand_example_iec60909():
    r = ENG.run_shortcircuit(hand_example())
    # 手算：ZQ = 1.1·10²/200·(0.4/10.5)²，ZT = 0.06·0.4²/2，KT = 0.95·1.05/(1+0.6·0.06)
    zq = 1.1 * 10 ** 2 / 200 * (0.4 / 10.5) ** 2
    zt = 0.06 * 0.4 ** 2 / 2 * 0.95 * 1.05 / (1 + 0.6 * 0.06)
    ik = 1.05 * 0.4 / (math.sqrt(3) * (zq + zt))
    v = r.buses["lv"].values["3ph"]["max"]
    assert v.ikss_ka == pytest.approx(ik, rel=1e-3) and ik == pytest.approx(44.74, abs=0.01)
    assert r.buses["lv"].values["2ph"]["max"].ikss_ka == pytest.approx(ik * math.sqrt(3) / 2, rel=1e-3)
    assert r.buses["mv"].values["3ph"]["max"].ikss_ka == pytest.approx(200 / (math.sqrt(3) * 10), rel=1e-3)


def test_sc_min_requires_sk_min_and_is_not_defaulted():
    r = ENG.run_shortcircuit(hand_example())
    assert "min" not in r.buses["lv"].values["3ph"]
    assert any(i.code == "SC_SKIPPED" and "最小方式短路容量" in i.message for i in r.issues)
    r = ENG.run_shortcircuit(hand_example(sk_min_mva=100, rx_min=1e-4))
    assert r.buses["lv"].values["3ph"]["min"].ikss_ka < r.buses["lv"].values["3ph"]["max"].ikss_ka


def test_sc_1ph_dyn_lv_and_isolated_mv():
    """Dyn11：三角形绕组隔断系统零序，Z0 只有变压器，故单相短路大于三相；10 kV 不接地，不给单相短路。"""
    r = ENG.run_shortcircuit(hand_example())
    lv = r.buses["lv"].values
    zq = 1.1 * 10 ** 2 / 200 * (0.4 / 10.5) ** 2
    zt = 0.06 * 0.4 ** 2 / 2 * 0.95 * 1.05 / (1 + 0.6 * 0.06)
    ik1 = math.sqrt(3) * 1.05 * 0.4 / (2 * (zq + zt) + zt)  # √3·c·Un / (Z1 + Z2 + Z0)
    assert lv["1ph"]["max"].ikss_ka == pytest.approx(ik1, rel=1e-3)
    assert ik1 > lv["3ph"]["max"].ikss_ka
    assert "1ph" not in r.buses["mv"].values


def test_sc_converter_adds_k_times_rated_current():
    m = hand_example()
    base = ENG.run_shortcircuit(m).buses["lv"].values["3ph"]["max"].ikss_ka
    m.storages.append(Storage(id="s", bus="lv", sn_mva=1, k_fault=1.2))
    with_s = ENG.run_shortcircuit(m).buses["lv"].values["3ph"]["max"].ikss_ka
    assert with_s - base == pytest.approx(1.2 * 1 / (math.sqrt(3) * 0.4), rel=0.02)
    m.storages[0].k_fault = None
    r = ENG.run_shortcircuit(m)
    assert r.buses["lv"].values["3ph"]["max"].ikss_ka == pytest.approx(base)
    assert any(i.code == "NO_K_FAULT" for i in r.issues)


def test_sc_converter_only_island_is_estimate():
    """设计方案 §8 对照：0.4 kV 母线仅 1 MW 储能、限流 1.2 倍，约 1.7 kA。"""
    m = NetworkModel(buses=[Bus(id="b", vn_kv=0.4)], loads=[Load(id="l", bus="b", p_mw=0.3)],
                     storages=[Storage(id="s", bus="b", control="gfm", sn_mva=1, k_fault=1.2)],
                     sgens=[StaticGen(id="pv", bus="b", sn_mva=0.5, p_mw=0.1, k_fault=1.1)])
    r = ENG.run_shortcircuit(m)
    b = r.buses["b"]
    assert b.method == "estimate" and set(b.values) == {"3ph"}
    assert b.values["3ph"]["min"].ikss_ka == pytest.approx(1.2 / (math.sqrt(3) * 0.4)) == pytest.approx(1.732, abs=1e-3)
    assert b.values["3ph"]["max"].ikss_ka == pytest.approx((1.2 + 0.55) / (math.sqrt(3) * 0.4))
    assert any(i.code == "SC_ESTIMATE" for i in r.issues)


def test_sc_island_with_syncgen_uses_iec():
    m = NetworkModel(buses=[Bus(id="b", vn_kv=10)], loads=[Load(id="l", bus="b", p_mw=1)],
                     syncgens=[SyncGen(id="g", bus="b", sn_mva=5, xdss_pu=0.2, cos_phi=0.8)])
    b = ENG.run_shortcircuit(m).buses["b"]
    assert b.method == "iec60909"
    # Ik″ = c·Un / (√3·KG·Xd″)，KG = c / (1 + xd″·sinφ)（IEC 60909-0 发电机修正系数，UrG = Un）
    xd = 0.2 * 10 ** 2 / 5
    kg = 1.1 / (1 + 0.2 * 0.6)
    assert b.values["3ph"]["max"].ikss_ka == pytest.approx(1.1 * 10 / (math.sqrt(3) * kg * xd), rel=1e-3)


def test_breaker_duty_check():
    m = hand_example()
    m.buses.append(Bus(id="lv2", vn_kv=0.4))
    m.switches.append(Switch(id="q", bus_a="lv", bus_b="lv2", ik_break_ka=40, ip_make_ka=200))
    codes = {i.code for i in ENG.run_shortcircuit(m).issues}
    assert "CB_BREAK" in codes and "CB_MAKE" not in codes


def test_grounding_lost_when_islanded_with_ungrounded_neutral():
    """主变高压侧中性点不接地运行：并网时由系统侧接地，没有问题；全站孤岛后 110 kV 侧失去接地点。"""
    m = demo_110kv()
    next(t for t in m.trafos if t.id == "T1").hv_neutral = "isolated"
    assert not [i for i in validate_model(m) if i.code == "NO_GROUND"]
    next(s for s in m.switches if s.id == "QF_PCC").closed = False
    errs = [i for i in validate_model(m) if i.code == "NO_GROUND"]
    assert len(errs) == 1 and "110 kV" in errs[0].message and errs[0].element == "B110"
    # 孤岛后该区不再按 IEC 60909 给单相短路
    r = ENG.run_shortcircuit(m)
    assert "1ph" not in r.buses["B110"].values and "3ph" in r.buses["B_PCC"].values
    # 中性点接地后恢复
    next(t for t in m.trafos if t.id == "T1").hv_neutral = "solid"
    assert not [i for i in validate_model(m) if i.code == "NO_GROUND"]


def test_grounding_capacitive_and_resistance_current():
    m = NetworkModel(
        buses=[Bus(id="h", vn_kv=110), Bus(id="a", vn_kv=10), Bus(id="b", vn_kv=10)],
        ext_grids=[ExternalGrid(id="g", bus="h")],
        trafos=[Transformer2W(id="t", hv_bus="h", lv_bus="a", sn_mva=20, vn_hv_kv=110, vn_lv_kv=10.5,
                              vk_percent=10, vector_group="YNd11")],
        lines=[Line(id="l", from_bus="a", to_bus="b", length_km=10, c_nf_per_km=300, c0_nf_per_km=280)],
    )
    z = next(z for z in analyse_grounding(m)[0] if z.vn_kv == 10)
    assert z.ic_a == pytest.approx(math.sqrt(3) * 2 * math.pi * 50 * 2.8e-6 * 10e3) and not z.c0_assumed
    m.meta.grounding[1].mode = "resistance"
    assert any(i.code == "NO_GROUND" for i in analyse_grounding(m)[1])
    m.grounding_devices.append(GroundingDevice(id="gd", bus="a", r_ohm=10))
    zones, issues = analyse_grounding(m)
    assert not issues
    assert next(z for z in zones if z.vn_kv == 10).ir_a == pytest.approx(10e3 / math.sqrt(3) / 10)


def test_n1_demo():
    r = run_n1(demo_110kv(), ENG)
    rows = {x.element: x for x in r.rows}
    assert rows["GRID"].islanded and rows["GRID"].converged and rows["GRID"].delta_f_hz < 0
    assert rows["T2"].lost_load_mw == pytest.approx(1.2) and rows["T2"].severity == 2
    assert rows["L_PV"].lost_load_mw == 0  # 光伏失电不算失负荷
    assert r.rows[0].severity >= r.rows[-1].severity


def test_batch_envelope_demo():
    r = run_batch(demo_110kv(), ENG)
    assert [s.id for s in r.scenarios] == ["S1", "S2", "S3", "S4", "S5"]
    assert all(s.ran and s.converged for s in r.scenarios)
    assert r.scenarios[3].modes == ["grid", "island"] and r.scenarios[3].delta_f_hz is not None
    env = {e.bus: e for e in r.envelope}
    e = env["B10_1"]
    # 最大值来自并网方式，最小值来自仅储能供电的孤岛（估算），两者相差一个数量级
    assert "并网" in e.ik_max_case and "S5" not in e.ik_max_case
    assert "孤岛" in e.ik_min_case and e.has_estimate
    assert e.ik_min_ka == pytest.approx(1.5 * 15 / (math.sqrt(3) * 10))
    assert e.ratio > 10


def test_scenario_state_only_touches_operational_fields():
    m = demo_110kv()
    m2 = m.with_state({"T1": {"sn_mva": 999, "tap_pos": 3}, "LD1": {"p_mw": 1.0}})
    t = next(t for t in m2.trafos if t.id == "T1")
    assert t.sn_mva == 50 and t.tap_pos == 3
    assert next(l for l in m2.loads if l.id == "LD1").p_mw == 1.0
    assert next(l for l in m.loads if l.id == "LD1").p_mw == 14


def test_sc_island_estimate_bounds_through_transformer():
    """孤岛估算穿过变压器时须受变压器阻抗限制，且上界不小于下界、不超过恒流源叠加值。"""
    m = demo_110kv()
    next(s for s in m.switches if s.id == "QF_PCC").closed = False
    r = ENG.run_shortcircuit(m)
    lv = r.buses["B04"].values["3ph"]
    stiff = 1.1 * 2 / (0.06 * math.sqrt(3) * 0.4)      # 仅站用变阻抗、高压侧电压刚性时的粗略上限
    assert lv["min"].ikss_ka < lv["max"].ikss_ka < stiff
    src = r.buses["B10_2"].values["3ph"]               # 构网储能出口母线
    assert src["min"].ikss_ka == pytest.approx(1.5 * 15 / (math.sqrt(3) * 10), rel=1e-6)
    assert src["max"].ikss_ka <= (1.5 * 15 + 1.1 * 20) / (math.sqrt(3) * 10) + 1e-9
    for b in r.buses.values():
        if b.method == "estimate":
            assert b.values["3ph"]["min"].ikss_ka <= b.values["3ph"]["max"].ikss_ka
