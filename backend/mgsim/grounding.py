"""接地分析：按电压等级划分"接地区"，检查各运行方式下的中性点接地并估算接地故障电流。

接地区：同一电气岛内不经变压器、仅经线路和闭合开关相连的母线集合。零序网络以它为界。
"""
from __future__ import annotations

import math
import re
from typing import Optional

from pydantic import BaseModel, Field

from .model import NetworkModel
from .topology import find_islands
from .validate import Issue

MODE_CN = {"solid": "直接接地", "isolated": "不接地", "resistance": "电阻接地", "resonant": "消弧线圈接地"}
_VG = re.compile(r"^(YN|Y|D|ZN|Z)(yn|y|d|zn|z)(\d*)$")


def parse_vector_group(vg: str) -> Optional[tuple[str, str]]:
    m = _VG.match((vg or "").strip())
    return (m.group(1), m.group(2)) if m else None


class GroundPoint(BaseModel):
    element: str
    mode: str
    r_ohm: Optional[float] = None


class Zone(BaseModel):
    index: int
    island: int
    vn_kv: float
    buses: list[str]
    design: str
    points: list[GroundPoint] = Field(default_factory=list)
    ok: bool = True
    c0_total_uf: float = 0.0
    c0_assumed: bool = False  # 有线路缺零序电容，以正序电容代替
    ic_a: Optional[float] = None  # 不接地/消弧线圈系统单相接地电容电流
    ir_a: Optional[float] = None  # 电阻接地系统单相接地电流的电阻分量
    effective: bool = False  # 可按 IEC 60909 计算单相短路


def analyse_grounding(model: NetworkModel) -> tuple[list[Zone], list[Issue]]:
    issues: list[Issue] = []
    buses = {b.id: b for b in model.buses}
    island_of: dict[str, int] = {}
    for isl in find_islands(model):
        if isl.mode != "dead":
            for b in isl.buses:
                island_of[b] = isl.index

    parent = {b: b for b in island_of}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for ln in model.lines:
        if ln.in_service and ln.from_bus in parent and ln.to_bus in parent:
            parent[find(ln.from_bus)] = find(ln.to_bus)
    for sw in model.switches:
        if sw.in_service and sw.closed and sw.bus_a in parent and sw.bus_b in parent:
            parent[find(sw.bus_a)] = find(sw.bus_b)

    groups: dict[str, list[str]] = {}
    for b in parent:
        groups.setdefault(find(b), []).append(b)

    def design(vn: float) -> str:
        for r in model.meta.grounding:
            if r.vn_min_kv < vn <= r.vn_max_kv:
                return r.mode
        return "isolated"

    zones: list[Zone] = []
    for n, bs in enumerate(groups.values()):
        vn = buses[bs[0]].vn_kv
        z = Zone(index=n, island=island_of[bs[0]], vn_kv=vn, buses=bs, design=design(vn))
        s = set(bs)
        for g in model.ext_grids:
            # 外部电网所在的接地区，接地由系统侧决定，视为满足设计接地方式
            if g.in_service and g.bus in s:
                z.points.append(GroundPoint(element=g.id, mode=z.design))
        for tr in model.trafos:
            if not tr.in_service:
                continue
            vg = parse_vector_group(tr.vector_group)
            if vg is None:
                continue
            for bus, conn, mode in ((tr.hv_bus, vg[0], tr.hv_neutral), (tr.lv_bus, vg[1], tr.lv_neutral)):
                if bus in s and conn.upper() in ("YN", "ZN") and mode != "isolated":
                    z.points.append(GroundPoint(element=tr.id, mode=mode, r_ohm=tr.neutral_r_ohm))
        for gd in model.grounding_devices:
            if gd.in_service and gd.bus in s:
                z.points.append(GroundPoint(element=gd.id, mode=gd.mode, r_ohm=gd.r_ohm))
        for ln in model.lines:
            if ln.in_service and ln.from_bus in s and ln.to_bus in s:
                c0 = ln.c0_nf_per_km
                if c0 is None:
                    c0, z.c0_assumed = ln.c_nf_per_km, z.c0_assumed or ln.c_nf_per_km > 0
                z.c0_total_uf += c0 * ln.length_km * ln.parallel * 1e-3

        modes = {p.mode for p in z.points}
        w = 2 * math.pi * model.meta.f_hz
        label = f"{vn:g} kV 接地区（{'、'.join(buses[b].name or b for b in bs[:3])}{' 等' if len(bs) > 3 else ''}）"
        if z.design == "solid":
            z.ok = z.effective = "solid" in modes
            if not z.ok:
                issues.append(Issue(severity="error", code="NO_GROUND", element=bs[0],
                                    message=f"{label} 设计为直接接地，但当前运行方式下没有直接接地的中性点。"
                                            "接地故障时非故障相电压升高，零序保护失去电流判据"))
        else:
            if z.design == "isolated":
                modes.discard("isolated")
                z.ok = not modes
                if modes:
                    issues.append(Issue(severity="warning", code="UNEXPECTED_GROUND", element=bs[0],
                                        message=f"{label} 设计为不接地，但存在接地点："
                                                f"{'、'.join(p.element for p in z.points)}"))
            else:
                z.ok = z.design in modes
                if not z.ok:
                    issues.append(Issue(severity="error", code="NO_GROUND", element=bs[0],
                                        message=f"{label} 设计为{MODE_CN[z.design]}，但当前运行方式下区内没有相应的接地装置"))
            # Ic = √3·ω·C0·Un；Un[kV]、C0[µF] -> A
            z.ic_a = math.sqrt(3) * w * z.c0_total_uf * 1e-6 * vn * 1e3
            rs = [p.r_ohm for p in z.points if p.mode == "resistance" and p.r_ohm]
            if rs:
                z.ir_a = sum(vn * 1e3 / math.sqrt(3) / r for r in rs)
        zones.append(z)
    return zones, issues
