"""Metric library: evaluates metrics.yaml expressions on one cell's summed counters."""
from __future__ import annotations

import ast
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

import numpy as np

from . import ta as ta_mod
from .config import RULES, read_yaml

FUNCS = {"pos": lambda x: max(x, 0.0), "max": max, "min": min, "abs": abs}
BUILTINS = {"ndays", "minutes"}


class Missing(Exception):
    """A counter the expression needs is not in the table."""


class Undefined(Exception):
    """Division by zero or an empty distribution: no value."""


@dataclass
class CellData:
    scalars: Dict[str, float] = field(default_factory=dict)
    vectors: Dict[str, np.ndarray] = field(default_factory=dict)
    ndays: float = 0.0
    minutes: float = 0.0
    cell_range_km: Optional[float] = None
    cache: Dict[str, Optional[float]] = field(default_factory=dict)


@dataclass
class MetricDef:
    id: str
    label: str
    unit: str
    better: str
    kind: str
    table: str
    expr: Optional[str]
    attempts: Optional[str]
    min_attempts: Optional[float]
    spec: dict


def _names(expr: str) -> Set[str]:
    out = set()
    for node in ast.walk(ast.parse(expr, mode="eval")):
        if isinstance(node, ast.Name):
            out.add(node.id)
    return out - set(FUNCS)


class MetricLib:
    def __init__(self, path: Optional[Path] = None):
        y = read_yaml(path or RULES / "metrics.yaml")
        self.aliases: Dict[str, List[str]] = {k: list(v) for k, v in (y.get("aliases") or {}).items()}
        self.dists: Dict[str, dict] = y.get("distributions") or {}
        self.defs: Dict[str, MetricDef] = {}
        for k, v in (y.get("metrics") or {}).items():
            self.defs[k] = MetricDef(
                id=k, label=v.get("label", k), unit=v.get("unit", ""), better=v.get("better", "high"),
                kind=v.get("kind", "expr"), table=v.get("table", "cell"), expr=v.get("expr"),
                attempts=v.get("attempts"), min_attempts=v.get("min_attempts"), spec=v)
        self._parsed: Dict[str, ast.Expression] = {}
        self.ta = ta_mod.settings(None)   # the engine sets config.yaml's ta: section

    def set_ta(self, cfg: Optional[dict]) -> None:
        self.ta = ta_mod.settings(cfg)

    # ---------------------------------------------------------------- counters
    def counters(self, metric_ids) -> Dict[str, Set[str]]:
        """{'cell': {...}, 'relation': {...}, 'irat': {...}, 'vector': {...}} needed by these metrics."""
        out: Dict[str, Set[str]] = {"cell": set(), "relation": set(), "irat": set(), "vector": set()}
        seen: Set[str] = set()

        def walk(mid: str, table: str):
            if mid in seen:
                return
            seen.add(mid)
            d = self.defs[mid]
            if d.kind == "distribution":
                out["vector"].add(self.dists[d.spec["dist"]]["counter"])
                return
            if d.kind == "ta":
                out["vector"].update({self.ta["att_counter"], self.ta["succ_counter"]})
                return
            if d.kind == "sibling_ratio":
                walk(d.spec["base"], table)
                return
            if d.kind == "zero_days":
                out["cell"].update({"pmRrcConnEstabAtt", "pmCellDowntimeAuto", "pmCellDowntimeMan"})
                return
            for e in (d.expr, d.attempts):
                if not e:
                    continue
                for n in _names(e):
                    if n in BUILTINS:
                        continue
                    if n in self.defs:
                        walk(n, self.defs[n].table)
                    elif n in self.aliases:
                        out[d.table].update(self.aliases[n])
                    else:
                        out[d.table].add(n)

        for m in metric_ids:
            if m in self.defs:
                walk(m, self.defs[m].table)
        return out

    # ---------------------------------------------------------------- evaluation
    def _eval(self, expr: str, cell: CellData) -> float:
        tree = self._parsed.get(expr)
        if tree is None:
            tree = self._parsed[expr] = ast.parse(expr, mode="eval")
        return self._node(tree.body, cell)

    def _node(self, n, cell: CellData) -> float:
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            return self._name(n.id, cell)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -self._node(n.operand, cell)
        if isinstance(n, ast.BinOp):
            a, b = self._node(n.left, cell), self._node(n.right, cell)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                if b == 0:
                    raise Undefined("division by zero")
                return a / b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS:
            return float(FUNCS[n.func.id](*[self._node(a, cell) for a in n.args]))
        raise ValueError(f"unsupported expression element: {ast.dump(n)}")

    def _name(self, name: str, cell: CellData) -> float:
        if name == "ndays":
            if not cell.ndays:
                raise Undefined("no days with data")
            return cell.ndays
        if name == "minutes":
            if not cell.minutes:
                raise Undefined("no period duration")
            return cell.minutes
        if name in self.defs:
            v = self.value(name, cell)
            if v is None:
                raise Undefined(f"{name} has no value")
            return v
        if name in self.aliases:
            parts = [cell.scalars[c] for c in self.aliases[name] if c in cell.scalars]
            if name in cell.scalars:
                parts.append(cell.scalars[name])
            if not parts:
                raise Missing(name)
            return float(sum(parts))
        if name in cell.scalars:
            return cell.scalars[name]
        raise Missing(name)

    def value(self, mid: str, cell: CellData) -> Optional[float]:
        """Value of an expr / distribution metric, None when undefined. Raises Missing."""
        if mid in cell.cache:
            return cell.cache[mid]
        d = self.defs[mid]
        try:
            if d.kind == "distribution":
                v = self._dist(d, cell)
            elif d.kind == "expr":
                v = self._eval(d.expr, cell)
            elif d.kind == "ta":
                v = self._ta(d, cell)
            else:
                raise ValueError(f"{mid}: kind {d.kind} is computed by the engine")
            if v is not None and (math.isnan(v) or math.isinf(v)):
                v = None
        except Undefined:
            v = None
        cell.cache[mid] = v
        return v

    def _ta(self, d: MetricDef, cell: CellData) -> Optional[float]:
        arr = cell.vectors.get(self.ta["succ_counter"])
        if arr is None:
            raise Missing(self.ta["succ_counter"])
        succ = ta_mod.bins(arr, self.ta)
        return ta_mod.stat(d.spec["stat"], succ, ta_mod.edges_km(cell.cell_range_km, self.ta), self.ta)

    def attempts(self, mid: str, cell: CellData) -> Optional[float]:
        d = self.defs[mid]
        if d.kind == "ta":
            arr = cell.vectors.get(self.ta["succ_counter"])
            return None if arr is None else float(ta_mod.bins(arr, self.ta).sum())
        if not d.attempts:
            return None
        try:
            return self._eval(d.attempts, cell)
        except (Missing, Undefined):
            return None

    def _dist(self, d: MetricDef, cell: CellData) -> Optional[float]:
        spec = self.dists[d.spec["dist"]]
        arr = cell.vectors.get(spec["counter"])
        if arr is None:
            raise Missing(spec["counter"])
        vals = np.asarray(spec["values"], dtype=float)
        cnt = np.zeros(len(vals))
        n = min(len(vals), len(arr))
        cnt[:n] = arr[:n]
        tot = cnt.sum()
        if tot <= 0:
            return None
        stat = d.spec.get("stat")
        if stat == "mean":
            return float((cnt * vals).sum() / tot)
        if stat == "pct_bins":
            idx = [i for i in d.spec.get("bins", []) if i < len(cnt)]
            return float(100 * cnt[idx].sum() / tot)
        if stat == "mean_power":
            return float(10 * np.log10((cnt * 10 ** (vals / 10)).sum() / tot))
        raise ValueError(f"{d.id}: unknown stat {stat}")
