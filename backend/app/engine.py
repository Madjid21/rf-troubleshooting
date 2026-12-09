"""Cells in -> checks out.

    eng = Engine(source, Config(), MetricLib(), load_tree())
    eng.resolve(["10001A", "L23_10001X"])          # node, FDD/TDD, carrier per cell, from the DIM
    eng.analyze(["10001A", ...], start, end)        # every check of the tree, per cell, with a status

Statuses
    TRIGGERED  out of the threshold            OK       within the threshold
    NO_DATA    counter missing / too few attempts
    INFO       shown for information (no threshold)
    MANUAL     a cause with no counter check: to verify by hand (alarms, CM, audit)
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .config import RULES, Config, read_yaml
from .db import Source
from .metrics import CellData, MetricLib, Missing

log = logging.getLogger(__name__)

TRIGGERED, OK, NO_DATA, INFO, MANUAL = "TRIGGERED", "OK", "NO_DATA", "INFO", "MANUAL"
CELL_COL = {"FDD": "EUtranCellFDD", "TDD": "EUtranCellTDD"}
DIM_COLS = ["ERBS_ID", "EUtranCellId", "CELL_TYPE", "earfcn", "earfcndl", "tac", "cellRange", "MODIFIED"]
COUNTER_NAME = re.compile(r"^pm[A-Za-z0-9]+$")
Key = Tuple[str, str]  # (node, cell)


def load_tree(path=None) -> Dict[str, Any]:
    return read_yaml(path or RULES / "tree.yaml")


def _num(v) -> Optional[float]:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) or np.isinf(f) else f


def rollup(statuses: Sequence[str]) -> str:
    """Status of a group from its members."""
    s = set(statuses)
    for st in (TRIGGERED, OK, NO_DATA, INFO):
        if st in s:
            return st
    return MANUAL


class Engine:
    def __init__(self, source: Source, cfg: Config, lib: MetricLib, tree: Dict[str, Any]):
        self.source, self.cfg, self.lib, self.tree = source, cfg, lib, tree
        self.causes: Dict[str, dict] = tree["causes"]
        ids = set()
        for k in tree["kpis"]:
            ids.update(k.get("metrics") or [])
            for s in k["sections"]:
                for e in s["entries"]:
                    ids.update(e.get("metrics") or [])
        for c in self.causes.values():
            ids.update(c.get("checks") or [])
        ids.update(g for m in list(ids) if m in self.lib.defs and (g := self.lib.defs[m].spec.get("gate")))
        self.metric_ids = [m for m in self.lib.defs if m in ids]
        self.tree_counters = sorted({c for cs in self.causes.values() for c in cs.get("counters") or []
                                     if COUNTER_NAME.match(c)})

    # ------------------------------------------------------------------ DIM
    def _dim(self, filters: Dict[str, Sequence[str]]) -> pd.DataFrame:
        dim = self.source.fetch(self.cfg.tables["dim_cell"], DIM_COLS, filters)
        if dim.empty:
            return dim
        dim = dim.copy()
        for c in ("ERBS_ID", "EUtranCellId"):
            dim[c] = dim[c].astype(str)
        if "MODIFIED" in dim.columns:
            dim = dim.sort_values("MODIFIED")
        return dim.drop_duplicates(["ERBS_ID", "EUtranCellId"], keep="last").reset_index(drop=True)

    @staticmethod
    def _duplex(row) -> str:
        return "TDD" if "TDD" in str(row.get("CELL_TYPE") or "").upper() else "FDD"

    @staticmethod
    def _layer(row) -> str:
        for k in ("earfcn", "earfcndl"):
            v = _num(row.get(k))
            if v is not None:
                return str(int(v))
        return ""

    def resolve(self, cells: Sequence[str]) -> Tuple[List[dict], List[str]]:
        want = list(dict.fromkeys(c.strip() for c in cells if c and c.strip()))
        if not want:
            return [], []
        dim = self._dim({"EUtranCellId": want})
        found, seen = [], set()
        for r in dim.to_dict("records"):
            found.append({"cell": r["EUtranCellId"], "node": r["ERBS_ID"], "duplex": self._duplex(r),
                          "layer": self._layer(r), "tac": _num(r.get("tac")), "cellRange": _num(r.get("cellRange"))})
            seen.add(r["EUtranCellId"])
        order = {c: i for i, c in enumerate(want)}
        found.sort(key=lambda f: (order.get(f["cell"], 1e9), f["node"]))
        return found, [c for c in want if c not in seen]

    # ------------------------------------------------------------------ data
    def _load(self, nodes_dx: Dict[str, List[str]], start: date, end: date, counters: Dict[str, set]):
        """Per (node, cell): CellData with summed counters; plus daily RRC rows for zero_days."""
        cfg, tcol = self.cfg, "DATE_ID"
        cells: Dict[Key, CellData] = {}
        daily: List[pd.DataFrame] = []
        scalar = sorted(counters["cell"] | set(self.tree_counters))
        for dx, nodes in nodes_dx.items():
            if not nodes:
                continue
            ccol = CELL_COL[dx]
            table = cfg.tables["cell"][dx] + "_DAY"
            df = self.source.fetch(table, [tcol, "ERBS", ccol, "PERIOD_DURATION"] + scalar, {"ERBS": nodes},
                                   tcol, start, end)
            if not df.empty and ccol in df.columns:
                df = df.rename(columns={ccol: "CELL"})
                df["ERBS"], df["CELL"] = df["ERBS"].astype(str), df["CELL"].astype(str)
                num = [c for c in df.columns if c not in (tcol, "ERBS", "CELL")]
                for c in num:
                    df[c] = pd.to_numeric(df[c], errors="coerce")
                sums = [c for c in num if not c.endswith("Max") and c != "PERIOD_DURATION"]
                maxs = [c for c in num if c.endswith("Max")]
                g = df.groupby(["ERBS", "CELL"])
                agg = g[sums].sum(min_count=1).join(g[maxs].max()) if maxs else g[sums].sum(min_count=1)
                nd = g[tcol].nunique()
                mins = g["PERIOD_DURATION"].sum() if "PERIOD_DURATION" in df.columns else nd * 1440
                for key, row in agg.iterrows():
                    cd = cells.setdefault(key, CellData())
                    cd.scalars.update({k: float(v) for k, v in row.items() if pd.notna(v)})
                    cd.ndays = float(nd.get(key, 0))
                    cd.minutes = float(mins.get(key, 0)) or cd.ndays * 1440
                keep = [c for c in ("pmRrcConnEstabAtt", "pmCellDowntimeAuto", "pmCellDowntimeMan") if c in df.columns]
                if "pmRrcConnEstabAtt" in keep:
                    daily.append(df.groupby(["ERBS", "CELL", tcol])[keep].sum(min_count=1).reset_index())
            vec = sorted(counters["vector"])
            if vec:
                vt = cfg.tables["cell_v"][dx] + "_DAY"
                vf = self.source.fetch(vt, [tcol, "ERBS", ccol, "DCVECTOR_INDEX"] + vec, {"ERBS": nodes}, tcol,
                                       start, end, int(cfg.setting("vector_max_index", 15)))
                if not vf.empty and ccol in vf.columns and "DCVECTOR_INDEX" in vf.columns:
                    vf = vf.rename(columns={ccol: "CELL"})
                    vf["ERBS"], vf["CELL"] = vf["ERBS"].astype(str), vf["CELL"].astype(str)
                    vf["DCVECTOR_INDEX"] = pd.to_numeric(vf["DCVECTOR_INDEX"], errors="coerce").astype(int)
                    have = [c for c in vec if c in vf.columns]
                    for c in have:
                        vf[c] = pd.to_numeric(vf[c], errors="coerce")
                    s = vf.groupby(["ERBS", "CELL", "DCVECTOR_INDEX"])[have].sum(min_count=1)
                    for (e, c), part in s.groupby(level=[0, 1]):
                        cd = cells.setdefault((e, c), CellData())
                        idx = part.index.get_level_values(2)
                        for ctr in have:
                            col = part[ctr]
                            if col.notna().any():
                                arr = np.zeros(int(idx.max()) + 1)
                                arr[idx.to_numpy()] = col.fillna(0).to_numpy()
                                cd.vectors[ctr] = arr
        self._load_relations("relation", nodes_dx, start, end, sorted(counters["relation"]), cells)
        if cfg.tables.get("irat_relation"):
            self._load_relations("irat_relation", nodes_dx, start, end, sorted(counters["irat"]), cells)
        dd = pd.concat(daily, ignore_index=True) if daily else pd.DataFrame()
        return cells, dd

    def _load_relations(self, kind, nodes_dx, start, end, counters, cells):
        if not counters:
            return
        nodes = sorted({n for ns in nodes_dx.values() for n in ns})
        table = self.cfg.tables[kind] + "_DAY"
        df = self.source.fetch(table, ["DATE_ID", "ERBS", "EUtranCellFDD", "EUtranCellTDD"] + counters,
                               {"ERBS": nodes}, "DATE_ID", start, end)
        if df.empty:
            return
        fdd = df["EUtranCellFDD"] if "EUtranCellFDD" in df.columns else pd.Series(None, index=df.index)
        tdd = df["EUtranCellTDD"] if "EUtranCellTDD" in df.columns else pd.Series(None, index=df.index)
        df = df.assign(CELL=fdd.where(fdd.notna() & (fdd.astype(str) != ""), tdd).astype(str),
                       ERBS=df["ERBS"].astype(str))
        have = [c for c in counters if c in df.columns]
        for c in have:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        for key, row in df.groupby(["ERBS", "CELL"])[have].sum(min_count=1).iterrows():
            cd = cells.setdefault(key, CellData())
            cd.scalars.update({k: float(v) for k, v in row.items() if pd.notna(v)})

    # ------------------------------------------------------------------ judging
    def _judge(self, mid: str, value: Optional[float], attempts: Optional[float], note: str = "") -> dict:
        d = self.lib.defs[mid]
        thr = self.cfg.threshold(mid)
        out = {"v": value, "a": attempts, "s": NO_DATA, "n": note}
        if value is None:
            out["n"] = note or "no value (no traffic or division by zero)"
            return out
        if d.attempts:
            need = float(d.min_attempts if d.min_attempts is not None else self.cfg.setting("min_attempts", 50))
            if attempts is None or attempts < need:
                out["n"] = f"only {0 if attempts is None else attempts:,.0f} attempts (min {need:,.0f})"
                return out
        if thr is None:
            out["s"] = INFO
        else:
            bad = value < thr if d.better == "high" else value > thr
            out["s"] = TRIGGERED if bad else OK
        return out

    def _evaluate(self, cells: Dict[Key, CellData], layers: Dict[Key, str], daily: pd.DataFrame,
                  targets: List[Key]) -> Dict[Key, Dict[str, dict]]:
        lib = self.lib
        raw: Dict[Key, Dict[str, Tuple[Optional[float], Optional[float], str]]] = {}
        for key, cd in cells.items():
            r = {}
            for mid in self.metric_ids:
                d = lib.defs[mid]
                if d.kind not in ("expr", "distribution"):
                    continue
                try:
                    r[mid] = (lib.value(mid, cd), lib.attempts(mid, cd), "")
                except Missing as exc:
                    r[mid] = (None, None, f"counter {exc} not reported")
            raw[key] = r
        out: Dict[Key, Dict[str, dict]] = {}
        for key in targets:
            cd = cells.get(key)
            res = {}
            for mid in self.metric_ids:
                d = lib.defs[mid]
                if cd is None:
                    res[mid] = self._judge(mid, None, None, "no counters for this cell in the period")
                    continue
                if d.kind == "sibling_ratio":
                    res[mid] = self._judge(mid, *self._sibling(key, d.spec["base"], cells, layers, raw))
                elif d.kind == "zero_days":
                    res[mid] = self._judge(mid, *self._zero_days(key, daily))
                elif d.table == "irat" and not self.cfg.tables.get("irat_relation"):
                    res[mid] = self._judge(mid, None, None, "IRAT relation table not configured")
                else:
                    v, a, note = raw[key].get(mid, (None, None, ""))
                    res[mid] = self._judge(mid, v, a, note)
            self._apply_gates(res)
            out[key] = res
        return out

    def _apply_gates(self, res: Dict[str, dict]) -> None:
        """A failure share (e.g. 60% of drops are UE lost) is only a problem when its KPI misses the target:
        shares always add up to 100%, so on a healthy cell one of them is always 'high'."""
        for mid, r in res.items():
            gate = self.lib.defs[mid].spec.get("gate")
            g = res.get(gate) if gate else None
            if r["s"] == TRIGGERED and g is not None and g["s"] == OK:
                r["s"] = OK
                r["n"] = f"high share, but {self.lib.defs[gate].label} meets its target"

    def _sibling(self, key: Key, base: str, cells, layers, raw):
        mine = self._base_value(key, base, cells, raw)
        if mine is None:
            return None, None, f"{base} has no value"
        sibs = [self._base_value(k, base, cells, raw) for k in cells
                if k != key and k[0] == key[0] and layers.get(k, "") == layers.get(key, "")]
        sibs = [s for s in sibs if s is not None]
        if not sibs:
            return None, None, "no sister cell on the same node and carrier"
        med = float(np.median(sibs))
        if med <= 0:
            return None, None, "sister cells have no traffic"
        return mine / med, None, f"{mine:,.0f} vs median {med:,.0f} of {len(sibs)} sister cell(s)"

    def _base_value(self, key, base, cells, raw):
        v = raw.get(key, {}).get(base)
        if v is not None:
            return v[0]
        try:
            return self.lib.value(base, cells[key])
        except (Missing, KeyError):
            return None

    @staticmethod
    def _zero_days(key: Key, daily: pd.DataFrame):
        if daily.empty:
            return None, None, "pmRrcConnEstabAtt not reported"
        d = daily[(daily["ERBS"] == key[0]) & (daily["CELL"] == key[1])]
        if d.empty:
            return None, None, "no daily rows"
        att = d["pmRrcConnEstabAtt"].fillna(0)
        down = sum(d[c].fillna(0) for c in ("pmCellDowntimeAuto", "pmCellDowntimeMan") if c in d.columns)
        busy = float(att.median()) >= 200
        if not busy and (att > 0).any():
            return 0.0, None, "low-traffic cell: not judged as sleeping"
        up = (down if isinstance(down, pd.Series) else pd.Series(0, index=d.index)) < 0.9 * 86400
        n = int(((att == 0) & up).sum())
        return float(n), None, f"{n} of {len(d)} day(s) up with no RRC attempt"

    # ------------------------------------------------------------------ analyze
    def analyze(self, cells: Sequence[str], start: Optional[date] = None, end: Optional[date] = None) -> dict:
        cfg = self.cfg
        if end is None:
            end = date.today() - timedelta(days=1)
        if start is None:
            start = end - timedelta(days=int(cfg.setting("default_days", 7)) - 1)
        if start > end:
            raise ValueError("start is after end")
        if (end - start).days + 1 > int(cfg.setting("max_days", 31)):
            raise ValueError(f"period longer than {cfg.setting('max_days', 31)} days")
        want = [c for c in dict.fromkeys(c.strip() for c in cells if c and c.strip())]
        if not want:
            raise ValueError("give at least one cell name")
        if len(want) > int(cfg.setting("max_cells", 200)):
            raise ValueError(f"at most {cfg.setting('max_cells', 200)} cells per run")

        found, unknown = self.resolve(want)
        notes: List[str] = []
        if unknown:
            notes.append(f"Not found in {cfg.tables['dim_cell']}: {', '.join(unknown)}")
        nodes = sorted({f["node"] for f in found})
        node_dim = self._dim({"ERBS_ID": nodes}) if nodes else pd.DataFrame(columns=DIM_COLS)
        nodes_dx: Dict[str, List[str]] = {"FDD": [], "TDD": []}
        layers: Dict[Key, str] = {}
        for r in node_dim.to_dict("records"):
            layers[(r["ERBS_ID"], r["EUtranCellId"])] = self._layer(r)
        for n in nodes:
            dxs = {f["duplex"] for f in found if f["node"] == n}
            for dx in dxs:
                nodes_dx[dx].append(n)
        for f in found:
            layers.setdefault((f["node"], f["cell"]), f["layer"])

        counters = self.lib.counters(self.metric_ids)
        data, daily = self._load(nodes_dx, start, end, counters) if found else ({}, pd.DataFrame())
        targets = [(f["node"], f["cell"]) for f in found]
        for k in targets:
            if k not in data:
                notes.append(f"{k[1]} ({k[0]}): no counters between {start} and {end}")
        results = self._evaluate(data, layers, daily, targets)

        out_cells, metrics, causes, entries, roots, ctrs = [], {}, {}, {}, {}, {}
        for f in found:
            key = (f["node"], f["cell"])
            m = results.get(key, {})
            name = f["cell"] if sum(1 for g in found if g["cell"] == f["cell"]) == 1 else f"{f['cell']} ({f['node']})"
            metrics[name] = m
            cs = {cid: rollup([m[x]["s"] for x in c.get("checks") or [] if x in m]) if c.get("checks") else MANUAL
                  for cid, c in self.causes.items()}
            causes[name] = cs
            es, rs = {}, {}
            for k in self.tree["kpis"]:
                rs[k["id"]] = rollup([m[x]["s"] for x in k.get("metrics") or [] if x in m])
                for s in k["sections"]:
                    for e in s["entries"]:
                        es[e["id"]] = rollup([m[x]["s"] for x in e.get("metrics") or [] if x in m])
            entries[name], roots[name] = es, rs
            cd = data.get(key)
            cv = {}
            if cd is not None:
                for c in self.tree_counters:
                    if c in cd.scalars:
                        cv[c] = cd.scalars[c]
                    elif c in cd.vectors:
                        cv[c] = float(cd.vectors[c].sum())
                    elif c in self.lib.aliases:
                        parts = [cd.scalars[a] for a in self.lib.aliases[c] if a in cd.scalars]
                        if parts:
                            cv[c] = float(sum(parts))
            ctrs[name] = cv
            out_cells.append({**f, "name": name, "ndays": cd.ndays if cd else 0,
                              "n_triggered": sum(1 for v in cs.values() if v == TRIGGERED)})

        def agg(per_cell: Dict[str, Dict[str, str]]) -> Dict[str, dict]:
            ids = next(iter(per_cell.values()), {}).keys()
            res = {}
            for i in ids:
                sts = [per_cell[c][i] for c in per_cell]
                res[i] = {"s": rollup(sts), "t": sum(1 for s in sts if s == TRIGGERED), "n": len(sts)}
            return res

        return {
            "inputs": {"cells": want, "start": str(start), "end": str(end), "source": self.source.name},
            "notes": notes,
            "unknown": unknown,
            "cells": out_cells,
            "metrics": metrics,
            "causes": causes,
            "entries": entries,
            "roots": roots,
            "counters": ctrs,
            "all": {"causes": agg(causes), "entries": agg(entries), "roots": agg(roots)},
        }

    def metric_defs(self) -> Dict[str, dict]:
        return {m: {"label": d.label, "unit": d.unit, "better": d.better, "threshold": self.cfg.threshold(m),
                    "expr": d.expr, "kind": d.kind}
                for m, d in self.lib.defs.items() if m in self.metric_ids}
