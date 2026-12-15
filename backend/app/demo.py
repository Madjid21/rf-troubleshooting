"""Synthetic ENIQ tables with planted faults, so the app runs with no database.

Demo cells (7 days ending yesterday):
    10001A       FDD  UL interference (PUSCH ~ -100 dBm) -> UE lost drops, high SARR
    10001B       FDD  MP load: RRC fails HighLoad, incoming HO rejected for high load
    10001C       FDD  clean reference cell
    L23_10001X   TDD  cell down (automatic) every day, drops on cell down, HO mobility licence rejects
    L23_10001Y   TDD  poor CQI, HO execution failures -> drops on HO execution
    10002A       FDD  overshooting (far timing advance) + an MP-load spike on ONE day (2 days ago) that fails
                      RRC SR / SSSR over the week; excluding that day in the day picker turns them green
    10002B       FDD  sleeping: no RRC attempt on two days while up
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List

import numpy as np
import pandas as pd

from .db import MemorySource

CELLS = [
    # node, cell, duplex, earfcn, tac
    ("10001L", "10001A", "FDD", 1850, 4101),
    ("10001L", "10001B", "FDD", 1850, 4101),
    ("10001L", "10001C", "FDD", 1850, 4101),
    ("10001LT", "L23_10001X", "TDD", 38950, 4101),
    ("10001LT", "L23_10001Y", "TDD", 38950, 4101),
    ("10002L", "10002A", "FDD", 1850, 4102),
    ("10002L", "10002B", "FDD", 1850, 4102),
]
DEMO_CELLS = [c[1] for c in CELLS]
N_DAYS = 14


def _shape(n: int, center: float, width: float) -> np.ndarray:
    x = np.arange(n)
    w = np.exp(-0.5 * ((x - center) / width) ** 2)
    return w / w.sum()


def _day_row(rng, cell: str, day_idx: int) -> Dict[str, float]:
    j = lambda v, s=0.04: float(max(0.0, round(v * (1 + rng.normal(0, s)))))  # noqa: E731
    att = j(20000)
    reatt = j(500)
    fail_parts = {
        "pmRrcConnEstabFailHighLoad": j(4), "pmRrcConnEstabFailOverload": 0.0,
        "pmRrcConnEstabFailLicActiveUsers": 0.0, "pmRrcConnEstabFailLic": 0.0,
        "pmRrcConnEstabFailBb": j(2), "pmRrcConnEstabFailBearerAdmissionRej": j(2),
        "pmRrcConnEstabFailMmeOvlMos": 0.0, "pmRrcConnEstabFailMmeOvlMod": 0.0,
        "pmRrcConnEstabFailUnspecified": j(3),
    }
    radio = j(20)
    r: Dict[str, float] = {"PERIOD_DURATION": 1440.0}
    drops = {"UeLost": j(30), "Ho": j(12), "Hpr": j(4), "TnFail": j(1), "Cdt": 0.0}
    cqi_center, pusch_center, down_auto = 10.0, 3.0, 0.0
    rej = {"pmHoPrepRejInHighLoad": 0.0, "pmHoPrepRejInOverload": 0.0, "pmHoPrepRejInLicMob": 0.0,
           "pmHoPrepRejInLicMultiErab": 0.0, "pmHoPrepRejInLicRlcUm": 0.0, "pmHoPrepRejInLicConnUsers": 0.0,
           "pmHoPrepRejInBearerAdmissionRej": j(2)}

    if cell == "10001A":
        pusch_center = 13.0
        drops["UeLost"] = j(420)
    if cell == "10001B":
        fail_parts["pmRrcConnEstabFailHighLoad"] = j(520)
        fail_parts["pmRrcConnEstabFailOverload"] = j(60)
        rej["pmHoPrepRejInHighLoad"] = j(60)
    if cell == "L23_10001X":
        down_auto = j(3200)
        drops["Cdt"] = j(260)
        rej["pmHoPrepRejInLicMob"] = j(20)
    if cell == "L23_10001Y":
        cqi_center = 5.0
        drops["Ho"] = j(160)
    if cell == "10002A" and day_idx == N_DAYS - 2:
        fail_parts["pmRrcConnEstabFailHighLoad"] = j(2600)
    if cell == "10002B" and day_idx in (N_DAYS - 3, N_DAYS - 5):
        att = reatt = radio = 0.0
        fail_parts = {k: 0.0 for k in fail_parts}

    fails = sum(fail_parts.values()) + radio
    succ = max(att - reatt - fails, 0.0)
    r.update({"pmRrcConnEstabAtt": att, "pmRrcConnEstabAttReatt": reatt, "pmRrcConnEstabSucc": succ, **fail_parts})
    s1_att = round(succ * 0.98)
    s1_succ = round(s1_att * 0.9993)
    r.update({"pmS1SigConnEstabAtt": s1_att, "pmS1SigConnEstabSucc": s1_succ, "pmS1SigConnEstabFailMmeOvlMos": 0.0})
    added = j(3000)
    r.update({"pmErabEstabAttInit": s1_succ, "pmErabEstabSuccInit": round(s1_succ * 0.998),
              "pmErabEstabAttAdded": added, "pmErabEstabSuccAdded": round(added * 0.996),
              "pmErabEstabAttAddedHoOngoing": j(10), "pmErabEstabFailGbrDlEnb": j(1), "pmErabEstabFailGbrUlEnb": 0.0,
              "pmErabEstabFailAddedLic": 0.0, "pmErabEstabFailInitLic": 0.0, "pmErabModFailLic": 0.0})
    enb_act = sum(drops.values()) + j(5)
    mme_act = j(10)
    r.update({f"pmErabRelAbnormalEnbAct{k}": v for k, v in drops.items()})
    r.update({"pmErabRelAbnormalEnbAct": enb_act, "pmErabRelAbnormalEnb": enb_act + j(50),
              "pmErabRelNormalEnb": j(25000) if att else 0.0, "pmErabRelMme": j(4000) if att else 0.0,
              "pmErabRelAbnormalMmeAct": mme_act, "pmErabRelMmeAct": j(3900), "pmErabRelMmeActEutra": j(3),
              "pmErabRelMmeActUnspecified": j(3), "pmErabRelMmeActUserInactivity": j(3800)})
    cb_att = j(30000)
    cf_att = j(3000)
    r.update({"pmRaAttCbra": cb_att, "pmRaSuccCbra": round(cb_att * 0.4), "pmRaFailCbraMsg2Disc": j(100),
              "pmRaFailCbraMsg1DiscOoc": j(50), "pmRaFailCbraMsg1DiscSched": j(20),
              "pmRaAttCfra": cf_att, "pmRaSuccCfra": round(cf_att * 0.97), "pmRaFailCfraMsg2Disc": j(10),
              "pmRaAllocCfra": cf_att, "pmRaUnassignedCfraFalse": j(100), "pmRaUnassignedCfraSum": j(1000)})
    r.update({"pmBadCovEvalReport": j(300), "pmBadCovSearchEvalReport": j(200), "pmCriticalBorderEvalReport": j(120),
              "pmRadioTbsPwrRestricted": j(5e5), "pmRadioTbsPwrUnrestricted": j(5e5),
              "pmUeCtxtRelSCEUtra": j(200), "pmUeCtxtRelSCWcdma": j(40), "pmRrcConnReestFailLicMtReest": 0.0,
              "pmCellDowntimeAuto": down_auto, "pmCellDowntimeMan": 0.0,
              "pmPrbUsedDlDtch": j(5e6), "pmPrbAvailDl": 1.2e7, "pmPrbUsedUlDtch": j(3e6), "pmPrbAvailUl": 1.2e7,
              "pmRrcConnMax": j(180), "pmRrcConnLevSum": j(9e5), "pmRrcConnLevSamp": 8640.0,
              "pmActiveUeDlMax": j(40), "pmRadioUeRepCqiDistr": 0.0})
    r.update(rej)
    r["_cqi"] = cqi_center
    r["_pusch"] = pusch_center
    return r


def demo_tables(end: date | None = None) -> Dict[str, pd.DataFrame]:
    end = end or date.today() - timedelta(days=1)
    days = [end - timedelta(days=N_DAYS - 1 - i) for i in range(N_DAYS)]
    rng = np.random.default_rng(7)
    ta_rng = np.random.default_rng(11)   # separate stream: TA does not shift the other demo values
    cell_rows: Dict[str, List[dict]] = {"FDD": [], "TDD": []}
    vec_rows: Dict[str, List[dict]] = {"FDD": [], "TDD": []}
    rel_rows: List[dict] = []
    for node, cell, dx, _, _ in CELLS:
        ccol = "EUtranCellFDD" if dx == "FDD" else "EUtranCellTDD"
        for di, d in enumerate(days):
            r = _day_row(rng, cell, di)
            cqi_c, pusch_c = r.pop("_cqi"), r.pop("_pusch")
            r.pop("pmRadioUeRepCqiDistr")
            cell_rows[dx].append({"DATE_ID": d, "ERBS": node, ccol: cell, **r})
            att = r["pmRrcConnEstabAtt"]
            shapes = {
                "pmRadioUeRepCqiDistr": _shape(16, cqi_c, 2.2) * att * 40,
                "pmRadioRecInterferencePwr": _shape(16, pusch_c, 1.2) * 86400,
                "pmRadioRecInterferencePwrPucch": _shape(16, max(pusch_c - 1, 2), 1.2) * 86400,
                "pmSinrPuschDistr": _shape(9, 6.5 if cell != "10001A" else 3.0, 1.3) * att * 10,
                "pmSinrPucchDistr": _shape(8, 5.5, 1.3) * att * 10,
            }
            # timing advance: 12 bins of 10 % of cellRange (15 km); most UEs within ~3 km, 10002A overshoots
            ci = DEMO_CELLS.index(cell)
            ta_c, ta_w = (4.5, 2.0) if cell == "10002A" else (0.7 + 0.12 * ci, 0.8 + 0.05 * ci)
            ta_c += ta_rng.normal(0, 0.12)   # a little day-to-day movement
            ta_succ = _shape(12, ta_c, ta_w) * att * 0.9 * (1 + ta_rng.normal(0, 0.05))
            ta_att = ta_succ / 0.45
            shapes["pmRaSuccTaDistr"] = np.round(ta_succ)
            shapes["pmRaAttTaDistr"] = np.round(ta_att)
            for idx in range(16):
                row = {"DATE_ID": d, "ERBS": node, ccol: cell, "DCVECTOR_INDEX": idx}
                for ctr, arr in shapes.items():
                    row[ctr] = float(round(arr[idx])) if idx < len(arr) else 0.0
                vec_rows[dx].append(row)
            for k in range(3):
                intra_att = float(round(1500 * (1 + rng.normal(0, 0.05))))
                inter_att = float(round(300 * (1 + rng.normal(0, 0.05))))
                exe_ratio = 0.90 if cell == "L23_10001Y" else 0.992
                p_i = round(intra_att * 0.997)
                p_x = round(inter_att * 0.995)
                rel_rows.append({
                    "DATE_ID": d, "ERBS": node,
                    "EUtranCellFDD": cell if dx == "FDD" else None, "EUtranCellTDD": cell if dx == "TDD" else None,
                    "EUtranCellRelation": f"{cell}_N{k}",
                    "pmHoPrepAttLteIntraF": intra_att, "pmHoPrepSuccLteIntraF": p_i,
                    "pmHoExeAttLteIntraF": p_i, "pmHoExeSuccLteIntraF": round(p_i * exe_ratio),
                    "pmHoPrepAttLteInterF": inter_att, "pmHoPrepSuccLteInterF": p_x,
                    "pmHoExeAttLteInterF": p_x, "pmHoExeSuccLteInterF": round(p_x * 0.985),
                    "pmHoPrepAttLteInterFLb": 50.0, "pmHoPrepSuccLteInterFLb": 49.0,
                    "pmHoExeAttLteInterFLb": 49.0, "pmHoExeSuccLteInterFLb": 48.0,
                })
    dim = pd.DataFrame([{"ERBS_ID": n, "EUtranCellId": c, "CELL_TYPE": dx, "earfcn": f, "tac": t,
                         "cellRange": 15, "MODIFIED": pd.Timestamp(end)} for n, c, dx, f, t in CELLS])
    return {
        "DC.DC_E_ERBS_EUTRANCELLFDD_DAY": pd.DataFrame(cell_rows["FDD"]),
        "DC.DC_E_ERBS_EUTRANCELLTDD_DAY": pd.DataFrame(cell_rows["TDD"]),
        "DC.DC_E_ERBS_EUTRANCELLFDD_V_DAY": pd.DataFrame(vec_rows["FDD"]),
        "DC.DC_E_ERBS_EUTRANCELLTDD_V_DAY": pd.DataFrame(vec_rows["TDD"]),
        "DC.DC_E_ERBS_EUTRANCELLRELATION_DAY": pd.DataFrame(rel_rows),
        "DC.DIM_E_LTE_EUCELL_CELL": dim,
    }


def demo_source(end: date | None = None) -> MemorySource:
    return MemorySource(demo_tables(end), name="demo")
