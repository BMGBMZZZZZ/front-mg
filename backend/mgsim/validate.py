"""模型与拓扑校验。结果分 error / warning / info 三级。"""
from __future__ import annotations

from collections import Counter

from pydantic import BaseModel

from .model import NetworkModel
from .topology import find_islands


class Issue(BaseModel):
    severity: str  # error | warning | info
    code: str
    element: str | None = None
    message: str


_BUS_REFS = {
    "ext_grids": ["bus"], "loads": ["bus"], "sgens": ["bus"], "storages": ["bus"],
    "syncgens": ["bus"], "lines": ["from_bus", "to_bus"], "trafos": ["hv_bus", "lv_bus"],
    "switches": ["bus_a", "bus_b"], "grounding_devices": ["bus"], "compensators": ["bus"],
}


def validate_model(model: NetworkModel) -> list[Issue]:
    issues: list[Issue] = []

    def add(sev, code, el, msg):
        issues.append(Issue(severity=sev, code=code, element=el, message=msg))

    dup = [i for i, c in Counter(e.id for e in model.all_elements()).items() if c > 1]
    for i in dup:
        add("error", "DUP_ID", i, f"元件标识重复：{i}")

    buses = {b.id: b for b in model.buses}
    if not buses:
        add("error", "NO_BUS", None, "模型中没有母线")
        return issues

    for coll, fields in _BUS_REFS.items():
        for el in getattr(model, coll):
            for f in fields:
                ref = getattr(el, f)
                if ref is None:
                    add("error", "UNCONNECTED", el.id, f"{el.name or el.id}：端子 {f} 未接线")
                elif ref not in buses:
                    add("error", "BAD_REF", el.id, f"{el.name or el.id}：引用了不存在的母线 {ref}")

    def vn(ref):
        b = buses.get(ref) if ref else None
        return b.vn_kv if b else None

    for ln in model.lines:
        a, b = vn(ln.from_bus), vn(ln.to_bus)
        if a and b and abs(a - b) / max(a, b) > 1e-6:
            add("error", "VN_MISMATCH", ln.id, f"线路 {ln.name or ln.id} 两端母线电压等级不同（{a} / {b} kV）")
        if ln.from_bus and ln.from_bus == ln.to_bus:
            add("error", "SELF_LOOP", ln.id, f"线路 {ln.name or ln.id} 两端接在同一母线")
    for sw in model.switches:
        a, b = vn(sw.bus_a), vn(sw.bus_b)
        if a and b and abs(a - b) / max(a, b) > 1e-6:
            add("error", "VN_MISMATCH", sw.id, f"开关 {sw.name or sw.id} 两侧母线电压等级不同（{a} / {b} kV）")
    for tr in model.trafos:
        for side, ref, rated in (("高压", tr.hv_bus, tr.vn_hv_kv), ("低压", tr.lv_bus, tr.vn_lv_kv)):
            v = vn(ref)
            if v and abs(rated - v) / v > 0.10:
                add("warning", "TRAFO_VN", tr.id,
                    f"变压器 {tr.name or tr.id} {side}侧额定电压 {rated} kV 与母线 {v} kV 偏差超过 10 %")
        if tr.vn_hv_kv <= tr.vn_lv_kv:
            add("error", "TRAFO_SIDES", tr.id, f"变压器 {tr.name or tr.id} 高压侧额定电压不高于低压侧")
        if tr.oltc and (tr.tap_step_percent <= 0 or tr.tap_max <= tr.tap_min):
            add("warning", "OLTC_NO_TAP", tr.id, f"变压器 {tr.name or tr.id} 启用了有载调压，但没有定义分接头范围")
        elif tr.oltc and tr.oltc_band_pu < 0.6 * tr.tap_step_percent / 100:
            add("warning", "OLTC_BAND", tr.id,
                f"变压器 {tr.name or tr.id} 的调压死区 ±{tr.oltc_band_pu:g} pu 小于分接头级差 "
                f"{tr.tap_step_percent:g} % 的 0.6 倍，可能来回调档")
        if tr.vkr_percent > tr.vk_percent:
            add("error", "TRAFO_VK", tr.id, f"变压器 {tr.name or tr.id} 的 ukr 大于 uk")

    for c in model.compensators:
        if c.kind != "svg" and c.steps_on > c.steps_max:
            add("error", "COMP_STEPS", c.id, f"{c.name or c.id}：已投组数 {c.steps_on} 超过总组数 {c.steps_max}")
        if c.kind != "svg" and c.auto and c.vm_high_pu <= c.vm_low_pu:
            add("error", "COMP_BAND", c.id, f"{c.name or c.id}：自动投切的电压上限须高于下限")
    for g in model.ext_grids:
        if g.sk_max_mva is None:
            add("info", "NO_SK_MAX", g.id, f"{g.name or g.id}：未给出最大方式短路容量，短路计算前须补充")
        if g.sk_min_mva is None:
            add("warning", "NO_SK_MIN", g.id,
                f"{g.name or g.id}：未给出最小方式短路容量。保护灵敏度校验依赖该值，不能默认等于最大方式")
    if len([g for g in model.ext_grids if g.in_service]) > 1:
        add("warning", "MULTI_PCC", None,
            "存在多个投运的外部电网。本项目约定为单并网点；多并网点需提供含转移阻抗的多端口等值")

    for s in list(model.storages) + list(model.sgens) + list(model.syncgens):
        if abs(s.p_mw) > s.sn_mva * (1 + 1e-9):
            add("warning", "P_GT_SN", s.id, f"{s.name or s.id}：有功设定 {s.p_mw} MW 超过额定容量 {s.sn_mva} MVA")

    # 电气岛
    by_bus: dict[str, list] = {}
    for coll in ("loads", "sgens", "storages", "syncgens"):
        for el in getattr(model, coll):
            if el.in_service and el.bus in buses:
                by_bus.setdefault(el.bus, []).append(el)
    for isl in find_islands(model):
        members = [e for b in isl.buses for e in by_bus.get(b, [])]
        label = f"电气岛 {isl.index + 1}（{len(isl.buses)} 条母线）"
        if isl.mode == "dead":
            if members:
                add("error", "DEAD_ISLAND", isl.buses[0],
                    f"{label} 无外部电网也无构网源（构网型储能或同步机），其中 {len(members)} 个投运元件将失电")
            elif len(isl.buses) == 1 and len(buses) > 1:
                add("warning", "ISOLATED_BUS", isl.buses[0], f"母线 {buses[isl.buses[0]].name or isl.buses[0]} 孤立")
        elif isl.mode == "island":
            add("info", "ISLANDED", isl.buses[0],
                f"{label} 处于孤岛运行，构网源：{', '.join(isl.forming)}。"
                "各接地区的中性点接地检查结果见下")
    if not has_errors(issues):
        from .grounding import analyse_grounding  # 避免循环导入
        issues.extend(analyse_grounding(model)[1])
    prof = {p.id: p for p in model.profiles}
    if len(prof) != len(model.profiles):
        add("error", "DUP_PROFILE", None, "时序曲线标识重复")
    for p in model.profiles:
        per_day = 24 * 60 // p.step_min
        if not p.values:
            add("error", "PROFILE_EMPTY", None, f"时序曲线 {p.name or p.id} 没有数据")
        elif len(p.values) % per_day:
            add("warning", "PROFILE_LEN", None,
                f"时序曲线 {p.name or p.id} 长度 {len(p.values)} 不是整日（每日 {per_day} 点），循环使用时会错位")
        if any(v < 0 for v in p.values):
            add("warning", "PROFILE_NEG", None, f"时序曲线 {p.name or p.id} 含负值")
    for el in list(model.loads) + list(model.sgens):
        if el.profile and el.profile not in prof:
            add("error", "BAD_PROFILE", el.id, f"{el.name or el.id}：引用了不存在的时序曲线 {el.profile}")
    scen_ids = [s.id for s in model.scenarios]
    for i in {x for x in scen_ids if scen_ids.count(x) > 1}:
        add("error", "DUP_SCENARIO", None, f"运行方式标识重复：{i}")
    return issues


def has_errors(issues: list[Issue]) -> bool:
    """是否存在阻止计算的错误。失去接地点（NO_GROUND）是运行问题，不妨碍潮流与短路计算。"""
    return any(i.severity == "error" and i.code != "NO_GROUND" for i in issues)
