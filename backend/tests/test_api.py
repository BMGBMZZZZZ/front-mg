from fastapi.testclient import TestClient

from mgsim import storage
from mgsim.api import app

c = TestClient(app)


def test_engines_and_example_roundtrip(tmp_path, monkeypatch):
    engines = {e["name"]: e for e in c.get("/api/engines").json()}
    assert engines["pandapower"]["available"] and not engines["powerfactory"]["available"]

    model = c.get("/api/examples/demo_110kv").json()
    r = c.post("/api/loadflow", json={"model": model, "engine": "pandapower"}).json()
    assert r["ran"] and r["result"]["converged"]

    assert c.post("/api/loadflow", json={"model": model, "engine": "powerfactory"}).status_code == 503

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    assert c.put("/api/projects/演示 工程-1", json=model).status_code == 200
    assert c.get("/api/projects").json() == ["演示 工程-1"]
    assert c.get("/api/projects/演示 工程-1").json() == model


def test_project_name_rejects_traversal(tmp_path, monkeypatch):
    import pytest
    from mgsim.examples import demo_110kv
    monkeypatch.setattr(storage, "ROOT", tmp_path / "projects")
    for bad in ("../x", "..", "a/b", "a\\b", ""):
        with pytest.raises(ValueError):
            storage.save_project(bad, demo_110kv())
    assert not list(tmp_path.rglob("model.json"))


def test_invalid_model_does_not_run():
    model = c.get("/api/examples/demo_110kv").json()
    model["loads"][0]["bus"] = None
    r = c.post("/api/loadflow", json={"model": model}).json()
    assert not r["ran"] and r["result"] is None
