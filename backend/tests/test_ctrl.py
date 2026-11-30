import numpy as np
import pytest

from mgsim.engines import ENGINES
from mgsim.examples import demo_110kv
from mgsim.model import (Bus, ExternalGrid, Line, Load, NetworkModel, Profile, StaticGen, Transformer2W)
from mgsim.timeseries import _q_target, run_timeseries

ENG = ENGINES["pandapower"]


def feeder(tap_pos=0, **pv):
    """110/10 kV 主变带 6 km 馈线，线末 12 MW 光伏与 2 MW 负荷；光伏满发时线末过电压。

    tap_pos=0 时主变低压侧空载电压约 1.08 pu（系统 1.03 pu、变比 110/10.5），本身就超上限；
    tap_pos=4 时约 1.03 pu，过电压只来自光伏沿馈线的抬升。"""
    m = NetworkModel(
        buses=[Bus(id="hv", vn_kv=110), Bus(id="mv", vn_kv=10), Bus(id="end", vn_kv=10)],
        ext_grids=[ExternalGrid(id="g", bus="hv", vm_pu=1.03)],
        trafos=[Transformer2W(id="t", hv_bus="hv", lv_bus="mv", sn_mva=31.5, vn_hv_kv=110, vn_lv_kv=10.5,
                              vk_percent=10.5, vkr_percent=0.4, vector_group="YNd11",
                              tap_min=-8, tap_max=8, tap_step_percent=1.25, tap_pos=tap_pos)],
        lines=[Line(id="l", from_bus="mv", to_bus="end", length_km=6, r_ohm_per_km=0.16,
                    x_ohm_per_km=0.1, c_nf_per_km=250, max_i_ka=1.0)],
        loads=[Load(id="ld", bus="end", p_mw=2, q_mvar=0.6)],
        sgens=[StaticGen(id="pv", bus="end", p_mw=12, sn_mva=14, profile="p", **pv)],
        profiles=[Profile(id="p", kind="pv", step_min=60, values=[0, 0.3, 0.7, 1.0, 1.0, 0.5, 0, 0])],
    )
    m.meta.ts_step_min = 60
    return m


def test_q_target_curve():
    assert _q_target(1.0, 0.02, 0.06) == 0 and _q_target(1.02, 0.02, 0.06) == pytest.approx(0, abs=1e-12)
    assert _q_target(1.04, 0.02, 0.06) == pytest.approx(-0.5)
    assert _q_target(1.10, 0.02, 0.06) == -1 and _q_target(0.90, 0.02, 0.06) == 1
    assert _q_target(0.97, 0.02, 0.06) == pytest.approx(0.25)


def test_open_loop_baseline_has_overvoltage():
    r = run_timeseries(feeder())
    assert r.control == "open" and r.kpis["vm_max"] > 1.07 and r.kpis["hours_v_violation"] > 0
    assert r.kpis["tap_operations"] == 0 and r.kpis["e_net_curtailed_mwh"] == 0


def test_closed_mode_without_enabled_controls_equals_open():
    a, m = run_timeseries(feeder()), feeder()
    m.meta.ts_control.mode = "closed"
    b = run_timeseries(m)
    assert b.series["vm_max"] == pytest.approx(a.series["vm_max"], abs=1e-9)


def test_oltc_brings_lv_bus_into_band():
    m = feeder()
    m.meta.ts_control.mode = "closed"
    m.trafos[0].oltc, m.trafos[0].oltc_vm_pu, m.trafos[0].oltc_band_pu = True, 1.0, 0.015
    r = run_timeseries(m)
    assert r.kpis["ctrl_unsettled_steps"] == 0 and r.kpis["tap_operations"] >= 2
    mv = r.buses["mv"]
    assert 1.0 - 0.015 - 1e-6 <= mv.vm_min and mv.vm_max <= 1.0 + 0.015 + 1e-6
    # 高压侧 1.03 pu、变比 110/10.5：分接头须上调（高压侧调压，档位升高则低压侧电压降低）
    assert r.branches["t"].tap_max > 0 and "tap:t" in r.series
    assert r.kpis["vm_max"] < run_timeseries(feeder()).kpis["vm_max"]


def test_volt_var_absorbs_q_within_limit():
    base = run_timeseries(feeder())
    m = feeder(q_mode="volt_var", q_max_pct=33)
    m.meta.ts_control.mode = "closed"
    r = run_timeseries(m)
    assert r.kpis["ctrl_unsettled_steps"] == 0 and r.kpis["vm_max"] < base.kpis["vm_max"] - 0.005
    t = next(x for x in r.extremes if x.key == "vm_max")
    q, p = t.state["pv"]["q_mvar"], t.state["pv"]["p_mw"]
    assert q < 0 and abs(q) <= min(0.33 * 14, np.sqrt(14 ** 2 - p ** 2)) + 1e-6
    # 该时刻的无功应落在特性曲线上（松弛迭代收敛）
    v_end = ENG.run_loadflow(m.with_state(t.state)).buses["end"].vm_pu
    qmax = min(0.33 * 14, np.sqrt(14 ** 2 - p ** 2))
    assert q == pytest.approx(_q_target(v_end, 0.02, 0.06) * qmax, abs=0.03)


def test_curtailment_caps_voltage_at_limit():
    assert run_timeseries(feeder(tap_pos=4)).kpis["vm_max"] > 1.08   # 开环基线
    m = feeder(tap_pos=4, curtail_on_ov=True)
    m.meta.ts_control.mode = "closed"
    r = run_timeseries(m)
    assert r.kpis["ctrl_unsettled_steps"] == 0
    assert r.kpis["vm_max"] <= 1.07 + 1e-4 and r.kpis["hours_v_violation"] == 0
    assert r.kpis["vm_max"] > 1.06                    # 没有过度限发
    assert r.kpis["e_net_curtailed_mwh"] > 0
    # 限发电量在并网时由下网补足：下网偏差 = 网损 + 限发
    k = r.kpis
    assert k["e_import_dev_mwh"] - k["e_export_dev_mwh"] == pytest.approx(k["e_loss_mwh"] + k["e_net_curtailed_mwh"], rel=1e-3)


def test_all_controls_together_need_less_curtailment():
    only = feeder(tap_pos=4, curtail_on_ov=True)
    only.meta.ts_control.mode = "closed"
    both = feeder(tap_pos=4, curtail_on_ov=True, q_mode="volt_var")
    both.meta.ts_control.mode = "closed"
    both.trafos[0].oltc = True
    a, b = run_timeseries(only), run_timeseries(both)
    assert b.kpis["ctrl_unsettled_steps"] == 0 and b.kpis["hours_v_violation"] == 0
    assert b.kpis["e_net_curtailed_mwh"] < a.kpis["e_net_curtailed_mwh"]


@pytest.mark.parametrize("mode", ["open", "closed"])
def test_extremes_reproduce_as_snapshot(mode):
    """把极值时刻的运行量套回模型做单点潮流，应复现时序潮流在该时刻的结果。"""
    m = feeder(q_mode="volt_var", curtail_on_ov=True)
    m.trafos[0].oltc = True
    m.meta.ts_control.mode = mode
    r = run_timeseries(m)
    ex = {x.key: x for x in r.extremes}
    assert ex["load_max"].step == int(np.argmax(r.balance.series["load"]))
    for key, pick in (("vm_max", max), ("vm_min", min)):
        lf = ENG.run_loadflow(m.with_state(ex[key].state))
        got = pick(b.vm_pu for b in lf.buses.values())
        assert got == pytest.approx(ex[key].value, abs=2e-5)
        assert got == pytest.approx(r.series[key][ex[key].step], abs=2e-5)
    lf = ENG.run_loadflow(m.with_state(ex["loading_max"].state))
    assert max(b.loading_percent for b in lf.branches.values()) == pytest.approx(ex["loading_max"].value, abs=0.02)
    if mode == "closed":
        assert "tap_pos" in ex["vm_max"].state["t"]


def test_demo_extremes_and_islanded():
    r = run_timeseries(demo_110kv())
    keys = {x.key for x in r.extremes}
    assert {"load_max", "load_min", "gen_max", "import_max", "vm_max", "vm_min", "loading_max"} <= keys
    assert "export_max" not in keys and "df_min" not in keys   # 该日无上网、未孤岛
    m = demo_110kv()
    next(s for s in m.switches if s.id == "QF_PCC").closed = False
    assert "df_min" in {x.key for x in run_timeseries(m).extremes}
