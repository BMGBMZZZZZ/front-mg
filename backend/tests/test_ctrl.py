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


# ---------------------------------------------------------------- 补偿装置、协调限发、落盘
from mgsim.model import Compensator  # noqa: E402


def test_svg_holds_voltage_within_rating_in_plain_loadflow():
    m = feeder(tap_pos=4)
    m.sgens[0].profile = None
    base = ENG.run_loadflow(m).buses["end"].vm_pu
    assert base > 1.07
    m.compensators.append(Compensator(id="svg", bus="end", kind="svg", q_mvar=20, vm_pu=1.03))
    r = ENG.run_loadflow(m)
    assert r.buses["end"].vm_pu == pytest.approx(1.03, abs=1e-6)
    assert -20 <= r.injections["svg"].q_mvar < 0 and r.injections["svg"].p_mw == pytest.approx(0, abs=1e-9)
    m.compensators[0].q_mvar = 2          # 容量不足：顶到限值，电压介于两者之间
    r = ENG.run_loadflow(m)
    assert r.injections["svg"].q_mvar == pytest.approx(-2, abs=1e-6) and 1.03 < r.buses["end"].vm_pu < base


def test_capacitor_steps_scale_with_voltage_squared():
    m = feeder(tap_pos=4)
    m.sgens[0].in_service = False
    m.compensators.append(Compensator(id="c", bus="end", q_mvar=1.5, steps_max=3, steps_on=2))
    r = ENG.run_loadflow(m)
    v = r.buses["end"].vm_pu
    assert r.injections["c"].q_mvar == pytest.approx(2 * 1.5 * v * v, rel=1e-6)


def test_auto_capacitor_switching_follows_voltage_band():
    """重负荷、无光伏时线末电压偏低：电容器逐组投入；负荷退去后切除。"""
    m = feeder(tap_pos=6)
    m.sgens[0].in_service = False
    m.loads[0].p_mw, m.loads[0].q_mvar, m.loads[0].profile = 9, 5, "ld"
    m.profiles.append(Profile(id="ld", kind="load", step_min=60, values=[0.1, 0.1, 1, 1, 1, 1, 0.1, 0.1]))
    open_v = run_timeseries(m).kpis["vm_min"]
    m.compensators.append(Compensator(id="c", bus="end", q_mvar=1.5, steps_max=4, auto=True,
                                      vm_low_pu=0.97, vm_high_pu=1.04))
    m.meta.ts_control.mode = "closed"
    r = run_timeseries(m)
    steps = r.series["cap:c"]
    assert open_v < 0.95 and r.kpis["vm_min"] > open_v + 0.02
    assert steps[0] == 0 and max(steps[2:6]) >= 2 and steps[-1] < max(steps)
    assert r.kpis["cap_operations"] >= max(steps) and r.kpis["ctrl_unsettled_steps"] == 0
    ex = next(x for x in r.extremes if x.key == "vm_min")
    assert ex.state["c"]["steps_on"] == steps[ex.step]
    lf = ENG.run_loadflow(m.with_state(ex.state))
    assert min(b.vm_pu for b in lf.buses.values()) == pytest.approx(ex.value, abs=2e-5)


def two_feeders(scope):
    """两条馈线各带一台光伏：A 线长、过电压；B 线短、电压正常。只有 A 线光伏应被限发。"""
    m = feeder(tap_pos=4, curtail_on_ov=True)
    m.buses.append(Bus(id="endb", vn_kv=10))
    m.lines.append(Line(id="lb", from_bus="mv", to_bus="endb", length_km=0.5, r_ohm_per_km=0.16,
                        x_ohm_per_km=0.1, max_i_ka=1.0))
    m.sgens.append(StaticGen(id="pvb", bus="endb", p_mw=6, sn_mva=7, profile="p", curtail_on_ov=True))
    m.meta.ts_control.mode, m.meta.ts_control.curtail_scope = "closed", scope
    return m


def test_coordinated_curtailment_targets_sensitive_units_only():
    r = run_timeseries(two_feeders("coordinated"))
    assert r.kpis["ctrl_unsettled_steps"] == 0 and r.kpis["hours_v_violation"] == 0
    assert 1.06 < r.kpis["vm_max"] <= 1.07 + 1e-4
    ex = next(x for x in r.extremes if x.key == "vm_max")
    assert ex.state["pvb"]["p_mw"] == pytest.approx(6.0, abs=1e-6)     # B 线光伏未被限发
    assert ex.state["pv"]["p_mw"] < 12.0
    local = run_timeseries(two_feeders("local"))
    assert r.kpis["e_net_curtailed_mwh"] == pytest.approx(local.kpis["e_net_curtailed_mwh"], rel=0.05)


def test_coordinated_curtailment_handles_violation_at_bus_without_generation():
    """越限母线上没有电源（光伏经一段短线接入）：就地限发看不到，协调限发能处理。"""
    def build(scope):
        m = feeder(tap_pos=4, curtail_on_ov=True)
        m.buses.append(Bus(id="mid", vn_kv=10))
        m.lines[0].to_bus = "mid"
        m.lines.append(Line(id="l2", from_bus="mid", to_bus="end", length_km=0.05, r_ohm_per_km=0.16,
                            x_ohm_per_km=0.1, max_i_ka=1.0))
        m.meta.voltage_limits[0].upper_pct = 7
        m.meta.ts_control.mode, m.meta.ts_control.curtail_scope = "closed", scope
        return m
    r = run_timeseries(build("coordinated"))
    assert r.kpis["hours_v_violation"] == 0 and r.buses["mid"].vm_max <= 1.07 + 1e-4


def test_coordinated_does_not_curtail_when_violation_is_insensitive():
    """过电压来自主变变比（tap_pos=0，低压侧空载约 1.08 pu）时，就地限发会把出力降到零；
    协调限发对最严重母线逐步处理，最终同样无法消除，但不应报控制未稳定之外的异常。"""
    m = feeder(tap_pos=0, curtail_on_ov=True)
    m.meta.ts_control.mode = "closed"
    r = run_timeseries(m)
    assert r.kpis["failed_steps"] == 0 and r.kpis["hours_v_violation"] > 0


def test_detail_series_and_persistence(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from mgsim import storage
    from mgsim.api import app
    import time
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    c = TestClient(app)
    model = feeder(tap_pos=4).model_dump()
    model["meta"]["name"] = "proj"
    assert c.put("/api/projects/proj", json=model).status_code == 200
    jid = c.post("/api/timeseries?project=proj", json=model).json()["job"]
    for _ in range(300):
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] != "running":
            break
        time.sleep(0.1)
    assert j["status"] == "done" and j["result"]["has_detail"]
    live = c.get(f"/api/jobs/{jid}/series/end").json()["values"]
    assert len(live) == 8 and max(live) == pytest.approx(j["result"]["buses"]["end"]["vm_max"], abs=1e-4)
    assert c.get(f"/api/jobs/{jid}/series/nope").status_code == 404
    saved = c.get("/api/projects/proj/timeseries").json()
    assert saved["kpis"] == j["result"]["kpis"]
    assert c.get("/api/projects/proj/timeseries/series/end").json()["values"] == pytest.approx(live, abs=1e-5)
    assert c.get("/api/projects/proj/timeseries/series/l").json()["values"][3] > 0
    assert c.get("/api/projects/none/timeseries").status_code == 404
