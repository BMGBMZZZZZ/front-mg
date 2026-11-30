import math

import pandapower as pp
import pytest

from mgsim.engines import ENGINES
from mgsim.examples import demo_110kv
from mgsim.model import (Bus, ExternalGrid, Line, Load, NetworkModel, StaticGen,
                         Storage, Switch, Transformer2W)
from mgsim.validate import has_errors, validate_model

ENG = ENGINES["pandapower"]


def test_matches_native_pandapower():
    """适配器结果应与直接用 pandapower 建的同一网络逐位一致。"""
    m = NetworkModel(
        buses=[Bus(id="hv", vn_kv=110), Bus(id="mv", vn_kv=10), Bus(id="end", vn_kv=10)],
        ext_grids=[ExternalGrid(id="g", bus="hv", vm_pu=1.02)],
        trafos=[Transformer2W(id="t", hv_bus="hv", lv_bus="mv", sn_mva=40, vn_hv_kv=110,
                              vn_lv_kv=10.5, vk_percent=10.5, vkr_percent=0.4, pfe_kw=25,
                              i0_percent=0.1, vector_group="YNd11", tap_min=-8, tap_max=8,
                              tap_step_percent=1.25, tap_pos=2)],
        lines=[Line(id="l", from_bus="mv", to_bus="end", length_km=4, r_ohm_per_km=0.12,
                    x_ohm_per_km=0.1, c_nf_per_km=250, max_i_ka=0.6)],
        loads=[Load(id="ld", bus="end", p_mw=6, q_mvar=2)],
        sgens=[StaticGen(id="pv", bus="end", p_mw=2, sn_mva=3)],
    )
    r = ENG.run_loadflow(m)

    net = pp.create_empty_network(f_hz=50, sn_mva=100)
    b = [pp.create_bus(net, vn_kv=v) for v in (110, 10, 10)]
    pp.create_ext_grid(net, b[0], vm_pu=1.02)
    pp.create_transformer_from_parameters(
        net, b[0], b[1], sn_mva=40, vn_hv_kv=110, vn_lv_kv=10.5, vk_percent=10.5,
        vkr_percent=0.4, pfe_kw=25, i0_percent=0.1, shift_degree=330, tap_side="hv",
        tap_pos=2, tap_neutral=0, tap_min=-8, tap_max=8, tap_step_percent=1.25,
        tap_changer_type="Ratio")
    pp.create_line_from_parameters(net, b[1], b[2], length_km=4, r_ohm_per_km=0.12,
                                   x_ohm_per_km=0.1, c_nf_per_km=250, max_i_ka=0.6)
    pp.create_load(net, b[2], p_mw=6, q_mvar=2)
    pp.create_sgen(net, b[2], p_mw=2)
    pp.runpp(net, calculate_voltage_angles=True)

    assert r.converged
    for bid, i in zip(("hv", "mv", "end"), b):
        assert r.buses[bid].vm_pu == pytest.approx(net.res_bus.vm_pu[i], abs=1e-9)
        assert r.buses[bid].va_deg == pytest.approx(net.res_bus.va_degree[i], abs=1e-7)
    assert r.branches["l"].loading_percent == pytest.approx(net.res_line.loading_percent[0], abs=1e-7)
    assert r.branches["t"].loading_percent == pytest.approx(net.res_trafo.loading_percent[0], abs=1e-7)
    assert r.injections["g"].p_mw == pytest.approx(net.res_ext_grid.p_mw[0], abs=1e-9)
    # 分接头确实生效：与中性档结果不同
    m.trafos[0].tap_pos = 0
    assert abs(ENG.run_loadflow(m).buses["mv"].vm_pu - r.buses["mv"].vm_pu) > 1e-3


def test_two_bus_analytic():
    """单线路带纯有功负荷，用手算的电压方程校核（不依赖 pandapower 自身）。"""
    r_ohm, x_ohm, p = 1.0, 2.0, 5.0
    m = NetworkModel(
        buses=[Bus(id="a", vn_kv=10), Bus(id="b", vn_kv=10)],
        ext_grids=[ExternalGrid(id="g", bus="a")],
        lines=[Line(id="l", from_bus="a", to_bus="b", length_km=1, r_ohm_per_km=r_ohm,
                    x_ohm_per_km=x_ohm, max_i_ka=1)],
        loads=[Load(id="ld", bus="b", p_mw=p)],
    )
    # U2^4 + (2PR - U1^2) U2^2 + P^2 (R^2 + X^2) = 0，取高电压解（Q = 0）
    bq = 2 * p * r_ohm - 10 ** 2
    c = p ** 2 * (r_ohm ** 2 + x_ohm ** 2)
    u2 = math.sqrt((-bq + math.sqrt(bq ** 2 - 4 * c)) / 2)
    res = ENG.run_loadflow(m)
    assert res.buses["b"].v_kv == pytest.approx(u2, abs=1e-6)
    assert res.branches["l"].pl_mw == pytest.approx((p / u2) ** 2 * r_ohm, abs=1e-6)


def test_island_droop_sharing():
    """设计方案 §4.4 验算案例：10 MW 与 5 MW 构网储能，下垂 1 %，孤岛负荷 8 MW。"""
    m = NetworkModel(
        buses=[Bus(id="b", vn_kv=10)],
        loads=[Load(id="ld", bus="b", p_mw=8)],
        storages=[Storage(id="s1", bus="b", control="gfm", sn_mva=10, droop_percent=1),
                  Storage(id="s2", bus="b", control="gfm", sn_mva=5, droop_percent=1)],
    )
    r = ENG.run_loadflow(m)
    isl = r.islands[0]
    assert isl.mode == "island" and isl.converged
    assert r.injections["s1"].p_mw == pytest.approx(16 / 3, abs=1e-6)
    assert r.injections["s2"].p_mw == pytest.approx(8 / 3, abs=1e-6)
    assert isl.delta_f_hz == pytest.approx(-8 / 30, abs=1e-6)


def test_island_droop_with_setpoints_and_charging():
    """带设定值：光伏富余时构网储能吸收功率，频率升高。"""
    m = NetworkModel(
        buses=[Bus(id="b", vn_kv=10)],
        loads=[Load(id="ld", bus="b", p_mw=2)],
        sgens=[StaticGen(id="pv", bus="b", p_mw=5, sn_mva=6)],
        storages=[Storage(id="s1", bus="b", control="gfm", sn_mva=10, droop_percent=2, p_mw=1)],
    )
    r = ENG.run_loadflow(m)
    assert r.injections["s1"].p_mw == pytest.approx(-3, abs=1e-6)
    k = 10 / (0.02 * 50)
    assert r.islands[0].delta_f_hz == pytest.approx(4 / k, abs=1e-6)


def test_gfl_storage_sign():
    m = NetworkModel(
        buses=[Bus(id="b", vn_kv=10)],
        ext_grids=[ExternalGrid(id="g", bus="b")],
        storages=[Storage(id="s", bus="b", control="gfl", p_mw=3, sn_mva=5)],
    )
    r = ENG.run_loadflow(m)
    assert r.injections["s"].p_mw == pytest.approx(3)
    assert r.injections["g"].p_mw == pytest.approx(-3, abs=1e-6)  # 反送


def test_demo_grid_and_island():
    m = demo_110kv()
    assert not has_errors(validate_model(m))
    r = ENG.run_loadflow(m)
    assert r.converged and [i.mode for i in r.islands] == ["grid"]
    assert abs(r.islands[0].losses_mw) < 1.0

    next(s for s in m.switches if s.id == "QF_PCC").closed = False
    r = ENG.run_loadflow(m)
    modes = {i.mode for i in r.islands}
    assert modes == {"grid", "island"} and r.converged
    isl = next(i for i in r.islands if i.mode == "island")
    assert isl.delta_f_hz < 0 and isl.p_grid_mw == 0
    # 功率平衡闭合
    assert isl.p_gen_mw - isl.p_load_mw == pytest.approx(isl.losses_mw)
    assert 0 < isl.losses_mw < 0.5


def test_dead_island_is_error():
    m = demo_110kv()
    next(s for s in m.switches if s.id == "QF_TIE").closed = False
    next(s for s in m.switches if s.id == "QF_PCC").closed = False
    issues = validate_model(m)
    assert any(i.code == "DEAD_ISLAND" for i in issues)


def test_validation_catches_basics():
    m = NetworkModel(
        buses=[Bus(id="a", vn_kv=10), Bus(id="b", vn_kv=35)],
        lines=[Line(id="l", from_bus="a", to_bus="b")],
        loads=[Load(id="ld", bus=None), Load(id="ld2", bus="zzz")],
    )
    codes = {i.code for i in validate_model(m)}
    assert {"VN_MISMATCH", "UNCONNECTED", "BAD_REF"} <= codes


def test_island_droop_sharing_through_network():
    """有网络时由 pandapower 分布式平衡求解：增量按 K 之比 2:1 分担，功率平衡闭合。"""
    m = NetworkModel(
        buses=[Bus(id="a", vn_kv=10), Bus(id="b", vn_kv=10), Bus(id="c", vn_kv=10)],
        lines=[Line(id="l1", from_bus="a", to_bus="c", length_km=2, r_ohm_per_km=0.2, x_ohm_per_km=0.1, max_i_ka=1),
               Line(id="l2", from_bus="b", to_bus="c", length_km=1, r_ohm_per_km=0.2, x_ohm_per_km=0.1, max_i_ka=1)],
        loads=[Load(id="ld", bus="c", p_mw=8, q_mvar=2)],
        storages=[Storage(id="s1", bus="a", control="gfm", sn_mva=10, droop_percent=1, p_mw=1),
                  Storage(id="s2", bus="b", control="gfm", sn_mva=5, droop_percent=1, p_mw=-0.5)],
    )
    r = ENG.run_loadflow(m)
    isl = r.islands[0]
    assert r.converged and isl.mode == "island"
    d1 = r.injections["s1"].p_mw - 1
    d2 = r.injections["s2"].p_mw + 0.5
    assert d1 / d2 == pytest.approx(2.0, abs=1e-6)
    assert isl.losses_mw > 0
    assert isl.delta_f_hz == pytest.approx(-(d1 + d2) / 30, abs=1e-9)
    assert r.buses["c"].vm_pu < 1.0
