import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from mgsim.api import app
from mgsim.balance import resolve_profiles, run_balance, typical_profiles
from mgsim.examples import demo_110kv
from mgsim.model import (Bus, ExternalGrid, Load, NetworkModel, Profile, StaticGen, Storage)
from mgsim.timeseries import run_timeseries


def tiny(**dispatch):
    """4 小时、1 h 步长的手算算例：负荷恒 4 MW；光伏 0/10/10/0 MW；储能 5 MW / 10 MWh，SOC 50 %。"""
    m = NetworkModel(
        buses=[Bus(id="b", vn_kv=10)],
        ext_grids=[ExternalGrid(id="g", bus="b")],
        loads=[Load(id="ld", bus="b", p_mw=4)],
        sgens=[StaticGen(id="pv", bus="b", p_mw=10, sn_mva=10, profile="p")],
        storages=[Storage(id="s", bus="b", sn_mva=5, e_mwh=10, soc_percent=50)],
        profiles=[Profile(id="p", kind="pv", step_min=60, values=[0, 1, 1, 0])],
    )
    m.meta.ts_step_min = 60
    for k, v in dispatch.items():
        setattr(m.meta.dispatch, k, v)
    return m


def test_balance_hand_case_unlimited_grid():
    """效率取 1、SOC 10~90 %：
    t0 缺 4：放 4（E 5→1，下限 1）；t1 余 6：充 5（E→6），上网 1；
    t2 余 6：充 min(5,(9-6)/1)=3（E→9），上网 3；t3 缺 4：放 4（E→5）。"""
    r = run_balance(tiny(eff_charge=1.0, eff_discharge=1.0)).result
    s = r.series
    assert s["storage"] == pytest.approx([4, -5, -3, 4])
    assert s["grid"] == pytest.approx([0, -1, -3, 0])
    assert s["soc"] == pytest.approx([10, 60, 90, 50])
    assert s["curtailed"] == pytest.approx([0, 0, 0, 0]) and s["unmet"] == pytest.approx([0, 0, 0, 0])
    k = r.kpis
    assert k["e_load_mwh"] == pytest.approx(16) and k["e_export_mwh"] == pytest.approx(4)
    assert k["self_consumption_pct"] == pytest.approx((20 - 4) / 20 * 100)
    assert k["self_sufficiency_pct"] == pytest.approx(100)
    assert k["storage_cycles"] == pytest.approx(0.8)


def test_balance_anti_backfeed_curtails():
    """防逆流（上网上限 0）：上例中原本上网的 1 和 3 MW 变为弃电。"""
    d = run_balance(tiny(eff_charge=1.0, eff_discharge=1.0, p_export_max_mw=0))
    s = d.result.series
    assert s["grid"] == pytest.approx([0, 0, 0, 0]) and s["curtailed"] == pytest.approx([0, 1, 3, 0])
    assert d.sgen_p["pv"] == pytest.approx([0, 9, 7, 0])
    assert d.result.kpis["curtail_pct"] == pytest.approx(20)


def test_balance_efficiency_and_energy_conservation():
    r = run_balance(tiny()).result  # 效率 0.95 / 0.95
    s, k = r.series, r.kpis
    # t0：可放 (5-1)·0.95 = 3.8 MW，下网 0.2
    assert s["storage"][0] == pytest.approx(3.8) and s["grid"][0] == pytest.approx(0.2)
    # 逐步功率平衡：负荷 = 实发 + 储能 + 下网 + 缺电
    lhs = np.array(s["load"])
    rhs = np.array(s["gen_used"]) + np.array(s["storage"]) + np.array(s["grid"]) + np.array(s["unmet"])
    assert lhs == pytest.approx(rhs)
    # 储能能量守恒：ΔE = 充·ηc − 放/ηd
    de = k["e_charge_mwh"] * 0.95 - k["e_discharge_mwh"] / 0.95
    assert de == pytest.approx((s["soc"][-1] - 50) / 100 * 10)


def test_balance_islanded_detects_unmet():
    m = tiny(eff_charge=1.0, eff_discharge=1.0)
    m.ext_grids[0].in_service = False
    m.storages[0].control = "gfm"
    r = run_balance(m).result
    assert r.islanded and r.series["grid"] == pytest.approx([0, 0, 0, 0])
    assert r.series["curtailed"] == pytest.approx([0, 1, 3, 0])
    m.loads[0].p_mw = 6  # t0 需 6 MW，储能只能放 4 MWh/h 且功率上限 5
    r = run_balance(m).result
    assert r.kpis["e_unmet_mwh"] > 0 and any(i.code == "UNMET" for i in r.issues)


def test_profile_resampling_and_cycling():
    m = tiny()
    m.meta.ts_step_min = 15
    n, prof = resolve_profiles(m)
    assert n == 16 and prof["p"][:8].tolist() == [0, 0, 0, 0, 1, 1, 1, 1]
    m.meta.ts_days = 1
    n, prof = resolve_profiles(m)
    assert n == 96 and prof["p"][16:24].tolist() == [0, 0, 0, 0, 1, 1, 1, 1]
    m.profiles[0] = Profile(id="p", step_min=15, values=[0, 0, 1, 1, 2, 2, 2, 2])
    m.meta.ts_step_min, m.meta.ts_days = 60, None
    assert resolve_profiles(m)[1]["p"].tolist() == [0.5, 2.0]


def test_typical_profiles_shape():
    for step, n in ((15, 96), (60, 24)):
        ps = typical_profiles(step)
        assert all(len(p["values"]) == n and 0 <= min(p["values"]) and max(p["values"]) <= 1.0001 for p in ps)
        pv = next(p for p in ps if p["id"] == "TP_PV_CLEAR")["values"]
        assert pv[0] == 0 and max(pv) > 0.95 and pv[n // 2] > 0.95


def test_timeseries_single_bus_matches_balance():
    """单母线无网络：时序潮流的下网功率应与铜板平衡逐步一致，网损为零。"""
    r = run_timeseries(tiny(eff_charge=1.0, eff_discharge=1.0))
    assert r.kpis["failed_steps"] == 0
    assert r.series["grid_p"] == pytest.approx(r.balance.series["grid"], abs=1e-6)
    assert r.kpis["e_loss_mwh"] == pytest.approx(0, abs=1e-9)


def test_timeseries_demo_day():
    m = demo_110kv()
    r = run_timeseries(m)
    k, bal = r.kpis, r.balance.kpis
    assert r.n_steps == 96 and k["failed_steps"] == 0
    assert 0 < k["e_loss_mwh"] < 0.03 * bal["e_load_mwh"]
    # 有网络时下网电量比铜板多出的部分就是网损
    assert (k["e_import_dev_mwh"] - k["e_export_dev_mwh"]) == pytest.approx(k["e_loss_mwh"], rel=1e-3)
    assert set(r.buses) == {b.id for b in m.buses} and r.branches["T1"].loading_max > 0
    # 与单点潮流一致性：取光伏出力为零的第一步，按相同功率设定算潮流
    assert r.series["vm_min"][0] is not None and 0.9 < r.series["vm_min"][0] <= r.series["vm_max"][0] < 1.1


def test_timeseries_demo_islanded():
    m = demo_110kv()
    next(s for s in m.switches if s.id == "QF_PCC").closed = False
    r = run_timeseries(m)
    assert r.balance.islanded and r.kpis["failed_steps"] == 0
    # 示例的储能撑不住全天孤岛：铜板平衡报缺电，时序潮流必须把这一点显式报出
    unmet = r.balance.kpis["e_unmet_mwh"]
    assert unmet > 0 and any(i.code == "TS_UNMET" for i in r.issues)
    # 孤岛下构网源按下垂承担不平衡：比调度值多出的电量 = 缺电 + 网损
    assert r.kpis["e_forming_dev_mwh"] == pytest.approx(unmet + r.kpis["e_loss_mwh"], rel=1e-3)
    assert r.kpis["delta_f_min"] < 0

    # 减到储能撑得住的负荷后，偏差只剩网损
    for ld in m.loads:
        ld.p_mw, ld.q_mvar = ld.p_mw * 0.1, ld.q_mvar * 0.1
    r = run_timeseries(m)
    assert r.balance.kpis["e_unmet_mwh"] == pytest.approx(0, abs=1e-9)
    assert r.kpis["e_forming_dev_mwh"] == pytest.approx(r.kpis["e_loss_mwh"], rel=1e-3)


def test_api_job_roundtrip():
    c = TestClient(app)
    model = c.get("/api/examples/demo_110kv").json()
    assert len(c.get("/api/typical-profiles?step_min=60").json()) == 5
    assert c.post("/api/balance", json=model).json()["n_steps"] == 96
    jid = c.post("/api/timeseries", json=model).json()["job"]
    for _ in range(300):
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] != "running":
            break
        time.sleep(0.1)
    assert j["status"] == "done" and j["result"]["kpis"]["failed_steps"] == 0
