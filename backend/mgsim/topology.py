"""拓扑处理：按开关状态与支路投运状态划分电气岛，并判定各岛的运行方式。"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import NetworkModel


@dataclass
class Island:
    index: int
    buses: list[str]
    mode: str  # "grid" 并网 | "island" 孤岛 | "dead" 失电
    ext_grids: list[str] = field(default_factory=list)
    forming: list[str] = field(default_factory=list)  # 孤岛下的电压/频率支撑源


def find_islands(model: NetworkModel) -> list[Island]:
    ids = [b.id for b in model.buses if b.in_service]
    parent = {i: i for i in ids}

    def find(a: str) -> str:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        if a in parent and b in parent:
            parent[find(a)] = find(b)

    for ln in model.lines:
        if ln.in_service:
            union(ln.from_bus, ln.to_bus)
    for tr in model.trafos:
        if tr.in_service:
            union(tr.hv_bus, tr.lv_bus)
    for sw in model.switches:
        if sw.in_service and sw.closed:
            union(sw.bus_a, sw.bus_b)

    groups: dict[str, list[str]] = {}
    for i in ids:
        groups.setdefault(find(i), []).append(i)

    islands: list[Island] = []
    for n, buses in enumerate(sorted(groups.values(), key=lambda g: ids.index(g[0]))):
        bs = set(buses)
        grids = [g.id for g in model.ext_grids if g.in_service and g.bus in bs]
        forming = [s.id for s in model.storages
                   if s.in_service and s.control == "gfm" and s.bus in bs]
        forming += [g.id for g in model.syncgens if g.in_service and g.bus in bs]
        mode = "grid" if grids else ("island" if forming else "dead")
        islands.append(Island(index=n, buses=buses, mode=mode, ext_grids=grids, forming=forming))
    return islands
