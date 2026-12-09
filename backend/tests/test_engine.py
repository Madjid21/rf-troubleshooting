import math

import numpy as np
import pytest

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
])
def test_planted_faults_found(res, cell, cause):
    assert cause in triggered(res, cell)


def test_clean_cells_have_no_measured_problem(res):
    assert triggered(res, "10001C") == set()
    assert triggered(res, "10002A") == set()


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
