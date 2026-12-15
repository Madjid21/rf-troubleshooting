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


def test_days_and_export():
    import io

    from openpyxl import load_workbook

    a = client.post("/api/analyze", json={"cells": ["10002A", "10001C"]}).json()
    days = a["inputs"]["days"]
    assert client.post("/api/analyze", json={"cells": ["10002A"], "days": []}).status_code == 400
    b = client.post("/api/analyze", json={"cells": ["10002A", "10001C"], "days": days[:-2] + days[-1:]}).json()
    assert b["metrics"]["10002A"]["sssr"]["s"] == "OK"
    x = client.post("/api/export", json={"cells": ["10002A", "10001C"], "days": days[:-2] + days[-1:]})
    assert x.status_code == 200
    assert "rf-troubleshooting_" in x.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "Causes", "Checks", "Checks list", "Daily KPIs", "Timing advance",
                             "TA by day", "Counters", "Info"]
    assert wb["Summary"]["A2"].value == "10002A"
    assert days[-2] in wb["Info"]["B7"].value       # the excluded day is written down
