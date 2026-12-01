"""工程存储：一个工程对应一个文件夹，模型为 model.json。"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .model import NetworkModel

ROOT = Path(os.environ.get("MGSIM_PROJECTS", Path(__file__).resolve().parents[2] / "projects"))
_NAME = re.compile(r"^[\w一-鿿][\w一-鿿 .\-]{0,63}$")


def _dir(name: str) -> Path:
    if not _NAME.match(name) or ".." in name:
        raise ValueError("工程名只能包含中英文、数字、空格、点、下划线和连字符")
    return ROOT / name


def list_projects() -> list[str]:
    return sorted(p.parent.name for p in ROOT.glob("*/model.json")) if ROOT.exists() else []


def save_project(name: str, model: NetworkModel) -> None:
    d = _dir(name)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "model.json.tmp"
    tmp.write_text(model.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(d / "model.json")


def load_project(name: str) -> NetworkModel:
    return NetworkModel.model_validate_json((_dir(name) / "model.json").read_text(encoding="utf-8"))


# ---- 时序潮流结果落盘：结果 JSON + 逐元件序列（npz）----
def save_timeseries(name: str, result) -> bool:
    """工程已保存过才落盘。返回是否写入。"""
    d = _dir(name)
    if not (d / "model.json").exists():
        return False
    import numpy as np
    out = d / "results"
    out.mkdir(exist_ok=True)
    (out / "timeseries.json").write_text(result.model_dump_json(), encoding="utf-8")
    if result._detail:
        np.savez_compressed(out / "timeseries.npz", **result._detail)
    elif (out / "timeseries.npz").exists():
        (out / "timeseries.npz").unlink()
    return True


def load_timeseries(name: str) -> str:
    return (_dir(name) / "results" / "timeseries.json").read_text(encoding="utf-8")


def load_series(name: str, element: str) -> list:
    import numpy as np
    with np.load(_dir(name) / "results" / "timeseries.npz") as z:
        if element not in z.files:
            raise KeyError(element)
        return z[element].tolist()
