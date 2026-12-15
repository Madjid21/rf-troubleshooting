"""Timing advance of random access: pmRaAttTaDistr / pmRaSuccTaDistr.

Each counter is a 12-bin distribution. A bin is a PERCENTAGE OF THE CELL'S CONFIGURED cellRange
(Ericsson counter description): [0] 0-10 %, [1] 10-20 %, ... [9] 90-100 %, [10] 100-110 %, [11] 110-200 %.
So the distance of a bin depends on the cell: km = % / 100 x cellRange (DIM_E_LTE_EUCELL_CELL).

Statistics use SUCCESSFUL random access (real UEs), assuming the UEs are spread evenly inside a bin:
    mean     average distance of the UEs (bin midpoints)
    p50/p90  distance within which 50 % / 90 % of the UEs are
    far_pct  % of the UEs farther than far_km
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np

DEFAULTS = {
    "att_counter": "pmRaAttTaDistr",
    "succ_counter": "pmRaSuccTaDistr",
    "bins_pct_of_cell_range": [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 200],
    "far_km": 5.0,
    "default_cell_range_km": 15.0,
}


def settings(cfg: Optional[dict]) -> dict:
    return {**DEFAULTS, **(cfg or {})}


def range_km(cell_range: Optional[float], s: dict) -> float:
    return float(cell_range) if cell_range and cell_range > 0 else float(s["default_cell_range_km"])


def edges_km(cell_range: Optional[float], s: dict) -> np.ndarray:
    return np.asarray(s["bins_pct_of_cell_range"], dtype=float) / 100 * range_km(cell_range, s)


def bins(arr: Optional[np.ndarray], s: dict) -> np.ndarray:
    """The counter vector cut / padded to the number of TA bins."""
    n = len(s["bins_pct_of_cell_range"]) - 1
    out = np.zeros(n)
    if arr is not None:
        m = min(n, len(arr))
        out[:m] = np.nan_to_num(np.asarray(arr[:m], dtype=float))
    return out


def stat(name: str, succ: np.ndarray, edges: np.ndarray, s: dict) -> Optional[float]:
    tot = float(succ.sum())
    if tot <= 0:
        return None
    lo, hi = edges[:-1], edges[1:]
    if name == "mean":
        return float((succ * (lo + hi) / 2).sum() / tot)
    if name in ("p50", "p90"):
        target, cum = (0.5 if name == "p50" else 0.9) * tot, 0.0
        for i, c in enumerate(succ):
            if c > 0 and cum + c >= target:
                return float(lo[i] + (hi[i] - lo[i]) * (target - cum) / c)
            cum += c
        return float(hi[-1])
    if name == "far_pct":
        far = float(s["far_km"])
        share = np.clip((hi - far) / (hi - lo), 0, 1)   # part of each bin beyond far_km
        return float(100 * (succ * share).sum() / tot)
    raise ValueError(f"unknown TA stat {name}")


def summary(att: np.ndarray, succ: np.ndarray, cell_range: Optional[float], s: dict) -> Dict[str, object]:
    e = edges_km(cell_range, s)
    return {"range_km": range_km(cell_range, s), "edges_km": [round(float(x), 3) for x in e],
            "att": [float(x) for x in att], "succ": [float(x) for x in succ]}
