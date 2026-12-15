import math

import numpy as np
import pytest

from app import ta
from app.config import Config
from app.demo import DEMO_CELLS, demo_source
from app.engine import MANUAL, NO_DATA, OK, TRIGGERED, Engine, load_tree, rollup
from app.metrics import CellData, MetricLib, Missing


@pytest.fixture(scope="module")
def eng():
    return Engine(demo_source(), Config(), MetricLib(), load_tree())


@pytest.fixture(scope="module")
def res(eng):
    return eng.analyze(DEMO_CELLS + ["NOT_A_CELL"])


def test_tree_metrics_exist(eng):
    tree = load_tree()
    ids = set()
    for k in tree["kpis"]:
        ids |= set(k["metrics"])
        for s in k["sections"]:
            for e in s["entries"]:
                ids |= set(e["metrics"])
                assert all(c in tree["causes"] for c in e["causes"]), e["id"]
    for c in tree["causes"].values():
        ids |= set(c["checks"])
    assert ids <= set(eng.lib.defs)
    assert len(tree["causes"]) == 38


def test_every_metric_has_a_threshold_entry(eng):
    assert [m for m in eng.lib.defs if m not in eng.cfg.thresholds] == []


def triggered(res, cell):
    return {k for k, v in res["causes"][cell].items() if v == TRIGGERED}


@pytest.mark.parametrize("cell,cause", [
    ("10001A", "ul"),
    ("10001B", "load"),
    ("L23_10001X", "down-a"),
    ("L23_10001X", "lic-ho"),
    ("L23_10001X", "enb"),
    ("L23_10001Y", "sinr"),
    ("L23_10001Y", "hotune"),
    ("10002B", "sleep"),
    ("10002A", "cov"),        # overshooting: far timing advance
    ("10002A", "load"),       # MP-load spike on one day
])
def test_planted_faults_found(res, cell, cause):
    assert cause in triggered(res, cell)


def test_clean_cells_have_no_measured_problem(res):
    assert triggered(res, "10001C") == set()


def test_kpi_entries(res):
    assert res["metrics"]["10001A"]["sarr"]["s"] == TRIGGERED
    assert res["entries"]["10001A"]["R1"] == TRIGGERED          # UE lost
    assert res["metrics"]["10001B"]["rrc_sr"]["s"] == TRIGGERED
    assert res["metrics"]["L23_10001Y"]["ho_exe_sr_intra"]["s"] == TRIGGERED


def test_unknown_cell_and_manual_causes(res):
    assert res["unknown"] == ["NOT_A_CELL"]
    assert res["causes"]["10001C"]["pci"] == MANUAL
    assert res["metrics"]["10001C"]["irat_prep_sr"]["s"] == NO_DATA


def test_rollup_all_cells(res):
    allc = res["all"]["causes"]
    assert allc["ul"]["s"] == TRIGGERED and allc["ul"]["t"] == 1 and allc["ul"]["n"] == len(DEMO_CELLS)
    assert rollup([OK, NO_DATA]) == OK and rollup([]) == MANUAL


def test_expression_evaluator_and_aliases():
    lib = MetricLib()
    cd = CellData(scalars={"pmRrcConnEstabAtt": 1000, "pmRrcConnEstabAttReatt": 0, "pmRrcConnEstabSucc": 900,
                           "pmRrcConnEstabFailHighLoad": 30, "pmRrcConnEstabFailMpOverload": 20}, ndays=2)
    assert lib.value("rrc_sr", cd) == pytest.approx(90.0)
    assert lib.value("rrc_fail_share_mp_load", cd) == pytest.approx(50.0)   # alias sums its members
    with pytest.raises(Missing):
        lib.value("s1_sr", CellData())


def test_distributions():
    lib = MetricLib()
    cd = CellData(vectors={"pmRadioRecInterferencePwr": np.array([0] * 10 + [10] + [0] * 5)})
    assert lib.value("ul_interf_pusch_dbm", cd) == pytest.approx(-110.0)
    cq = CellData(vectors={"pmRadioUeRepCqiDistr": np.array([1, 1] + [0] * 14)})
    assert lib.value("cqi_low_pct", cq) == 100.0 and lib.value("cqi_avg", cq) == 0.5
    assert lib.value("cqi_avg", CellData(vectors={"pmRadioUeRepCqiDistr": np.zeros(16)})) is None


def test_bad_inputs(eng):
    with pytest.raises(ValueError):
        eng.analyze([])
    from datetime import date
    with pytest.raises(ValueError):
        eng.analyze(["10001A"], date(2026, 1, 10), date(2026, 1, 1))


def test_failure_share_needs_a_failing_kpi(res):
    """10001C is healthy: its drops are mostly UE lost, but SARR is fine, so nothing in Retainability is red."""
    m = res["metrics"]["10001C"]
    assert m["sarr"]["s"] == "OK"
    assert m["drop_share_uelost"]["s"] == "OK"
    assert "meets its target" in m["drop_share_uelost"]["n"]
    assert res["roots"]["10001C"]["retainability"] == "OK"


# ---------------------------------------------------------------- day selection
def test_excluding_the_bad_day_clears_it(eng):
    full = eng.analyze(["10002A", "10001C"])
    days = full["inputs"]["days"]
    bad = days[-2]
    assert full["metrics"]["10002A"]["sssr"]["s"] == TRIGGERED
    assert full["daily"]["10002A"][bad]["sssr"]["s"] == TRIGGERED
    assert full["daily"]["10002A"][days[0]]["sssr"]["s"] == "OK"
    part = eng.analyze(["10002A", "10001C"], days=[d for d in days if d != bad])
    assert part["inputs"]["days"] == [d for d in days if d != bad]
    assert part["metrics"]["10002A"]["sssr"]["s"] == "OK"
    assert "load" not in triggered(part, "10002A")
    assert part["cells"][0]["ndays"] == len(days) - 1
    # every day still listed, with its daily KPIs, so it can be ticked back
    assert [d["date"] for d in part["inputs"]["all_days"]] == days
    assert bad in part["daily"]["10002A"] and bad in part["daily"]["__all__"]


def test_day_changes_reuse_the_cache():
    src = demo_source()
    calls = []
    orig = src.fetch
    src.fetch = lambda *a, **k: calls.append(a[0]) or orig(*a, **k)
    e = Engine(src, Config(), MetricLib(), load_tree())
    r = e.analyze(["10001A"])
    n = len(calls)
    e.analyze(["10001A"], days=r["inputs"]["days"][:3])
    assert len(calls) == n
    e.analyze(["10001A"], refresh=True)
    assert len(calls) == 2 * n


def test_bad_day_selections(eng):
    with pytest.raises(ValueError):
        eng.analyze(["10001A"], days=[])
    with pytest.raises(ValueError):
        eng.analyze(["10001A"], days=["1999-01-01"])


# ---------------------------------------------------------------- timing advance
def test_ta_statistics_by_hand():
    s = ta.settings({"far_km": 5})
    edges = ta.edges_km(10, s)                      # cellRange 10 km: bins of 1 km, then 10-11, 11-20
    assert list(edges[:3]) == [0, 1, 2] and edges[-1] == 20
    succ = ta.bins(np.array([0, 50, 50, 0, 0, 0, 0, 0, 0, 0, 0, 0, 7, 7]), s)   # extra indexes are cut
    assert len(succ) == 12
    assert ta.stat("mean", succ, edges, s) == pytest.approx(2.0)                  # midpoints 1.5 and 2.5
    assert ta.stat("p50", succ, edges, s) == pytest.approx(2.0)
    assert ta.stat("p90", succ, edges, s) == pytest.approx(2.8)
    assert ta.stat("far_pct", succ, edges, s) == 0
    far = ta.bins(np.array([0, 0, 0, 0, 50, 50]), s)                              # 4-5 km and 5-6 km
    assert ta.stat("far_pct", far, edges, s) == pytest.approx(50)
    assert ta.stat("mean", np.zeros(12), edges, s) is None


def test_ta_in_the_result(res):
    m = res["metrics"]
    assert m["10002A"]["ta_far_pct"]["s"] == TRIGGERED
    assert m["10002A"]["ta_mean_km"]["s"] == "INFO" and m["10002A"]["ta_mean_km"]["v"] > 5
    assert m["10001C"]["ta_far_pct"]["s"] == "OK" and m["10001C"]["ta_mean_km"]["v"] < 4
    t = res["ta"]["10002A"]
    assert t["range_km"] == 15 and len(t["edges_km"]) == 13 and len(t["att"]) == len(t["succ"]) == 12
    assert sum(t["att"]) > sum(t["succ"]) > 0
    assert len(t["days"]) == len(res["inputs"]["all_days"])
