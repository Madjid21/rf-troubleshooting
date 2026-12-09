import os

os.environ["DATA_SOURCE"] = "demo"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def test_health_and_tree():
    assert client.get("/api/health").json()["source"] == "demo"
    t = client.get("/api/tree").json()
    assert [k["id"] for k in t["tree"]["kpis"]] == ["accessibility", "retainability", "mobility"]
    assert "sarr" in t["metrics"]


def test_resolve_and_analyze():
    r = client.post("/api/resolve", json={"cells": ["10001A", "zzz"]}).json()
    assert r["found"][0]["node"] == "10001L" and r["unknown"] == ["zzz"]
    a = client.post("/api/analyze", json={"cells": ["10001A", "10001C"]})
    assert a.status_code == 200
    body = a.json()
    assert body["causes"]["10001A"]["ul"] == "TRIGGERED"
    assert client.post("/api/analyze", json={"cells": []}).status_code == 422
