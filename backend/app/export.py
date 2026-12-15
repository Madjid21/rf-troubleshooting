"""Excel workbook of one analysis (what the screen shows, as tables)."""
from __future__ import annotations

import io
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

HEADER_FILL = PatternFill("solid", fgColor="111418")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TITLE_FONT = Font(bold=True, size=13)
LINE = Border(bottom=Side(style="thin", color="D9D9D9"))
STATUS_LABEL = {"TRIGGERED": "Problem", "OK": "OK", "NO_DATA": "No data", "INFO": "Info", "MANUAL": "Check by hand"}
STATUS_FILL = {
    "TRIGGERED": PatternFill("solid", fgColor="F8CBAD"),
    "OK": PatternFill("solid", fgColor="C6EFCE"),
    "NO_DATA": PatternFill("solid", fgColor="EDEDED"),
    "INFO": PatternFill("solid", fgColor="DDEBF7"),
    "MANUAL": PatternFill("solid", fgColor="FFF2CC"),
}
SUMMARY_KPIS = ["sssr", "rrc_sr", "erab_sr", "sarr", "hosr", "ta_mean_km", "ta_far_pct"]


def _fmt(unit: str) -> str:
    if unit in ("count", "users", "per day", "days"):
        return "#,##0"
    return "0.00"


def _limit(d: dict) -> str:
    t = d.get("threshold")
    if t is None:
        return "info only"
    return f"{'≥' if d.get('better') == 'high' else '≤'} {t:g} {d.get('unit', '')}".strip()


class _Sheet:
    """Rows with a styled header, frozen panes, filter and column widths."""

    def __init__(self, wb: Workbook, title: str, header: Sequence[str], widths: Optional[Dict[int, int]] = None):
        self.ws: Worksheet = wb.create_sheet(title)
        self.header = list(header)
        self.ws.append(self.header)
        for j in range(1, len(self.header) + 1):
            c = self.ws.cell(row=1, column=j)
            c.fill, c.font = HEADER_FILL, HEADER_FONT
            c.alignment = Alignment(wrap_text=True, vertical="center")
        self.ws.freeze_panes = "B2"
        self.widths = {j: max(10, min(len(str(h)) + 2, 40)) for j, h in enumerate(self.header, start=1)}
        self.widths.update(widths or {})

    def row(self, values: Iterable[Any], statuses: Optional[Dict[int, Optional[str]]] = None,
            formats: Optional[Dict[int, str]] = None) -> None:
        values = list(values)
        self.ws.append(values)
        r = self.ws.max_row
        for j, v in enumerate(values, start=1):
            c = self.ws.cell(row=r, column=j)
            c.border = LINE
            if statuses and statuses.get(j):
                c.fill = STATUS_FILL.get(statuses[j], PatternFill())
            if formats and j in formats and isinstance(v, (int, float)):
                c.number_format = formats[j]
            text = f"{v:,.2f}" if isinstance(v, float) else str(v if v is not None else "")
            self.widths[j] = max(self.widths.get(j, 10), min(len(text) + 2, 60))

    def close(self) -> None:
        for j, w in self.widths.items():
            self.ws.column_dimensions[get_column_letter(j)].width = w
        if self.ws.max_row > 1:
            self.ws.auto_filter.ref = f"A1:{get_column_letter(len(self.header))}{self.ws.max_row}"


def build_workbook(res: dict, tree: dict, defs: Dict[str, dict]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    cells = res["cells"]
    names = [c["name"] for c in cells]
    causes: Dict[str, dict] = tree["causes"]
    inp = res["inputs"]
    sel = set(inp["days"])

    # ---------------------------------------------------------------- Summary
    kp = [k for k in SUMMARY_KPIS if k in defs]
    sh = _Sheet(wb, "Summary", ["Cell", "Node", "Duplex", "Carrier", "TAC", "cellRange (km)", "Days used", "Problems",
                                 "Causes with a problem"] + [f"{defs[k]['label']} ({defs[k]['unit']})" for k in kp],
                {9: 50})
    for c in cells:
        m = res["metrics"].get(c["name"], {})
        bad = [causes[cid]["name"] for cid, s in res["causes"].get(c["name"], {}).items() if s == "TRIGGERED"]
        vals = [c["cell"], c["node"], c["duplex"], c.get("layer"), c.get("tac"), c.get("cellRange"), c.get("ndays"),
                c.get("n_triggered"), ", ".join(bad)]
        st, fm = {}, {}
        for i, k in enumerate(kp):
            r = m.get(k) or {}
            vals.append(r.get("v"))
            st[10 + i], fm[10 + i] = r.get("s"), _fmt(defs[k]["unit"])
        sh.row(vals, st, fm)
    sh.close()

    # ---------------------------------------------------------------- Causes (causes x cells)
    sh = _Sheet(wb, "Causes", ["Group", "Cause", "Checks"] + names, {2: 44, 3: 44})
    order = sorted(causes, key=lambda cid: (causes[cid]["group"], causes[cid]["name"]))
    for cid in order:
        c = causes[cid]
        sts = [res["causes"].get(n, {}).get(cid) for n in names]
        sh.row([c["group"], c["name"], ", ".join(defs.get(m, {}).get("label", m) for m in c.get("checks") or []) or "by hand"]
               + [STATUS_LABEL.get(s or "", "") for s in sts], {4 + i: s for i, s in enumerate(sts)})
    sh.close()

    # ---------------------------------------------------------------- Checks (checks x cells)
    used = [m for m in defs if any(m in (res["metrics"].get(n) or {}) for n in names)]
    sh = _Sheet(wb, "Checks", ["Check", "Metric", "Unit", "Limit"] + names, {1: 46})
    for m in used:
        d = defs[m]
        rs = [(res["metrics"].get(n) or {}).get(m) or {} for n in names]
        sh.row([d["label"], m, d["unit"], _limit(d)] + [r.get("v") for r in rs],
               {5 + i: r.get("s") for i, r in enumerate(rs)}, {5 + i: _fmt(d["unit"]) for i in range(len(rs))})
    sh.close()

    # ---------------------------------------------------------------- Checks list (one row per cell x check)
    used_by: Dict[str, List[str]] = {}
    for cid, c in causes.items():
        for m in c.get("checks") or []:
            used_by.setdefault(m, []).append(c["name"])
    sh = _Sheet(wb, "Checks list", ["Cell", "Check", "Metric", "Value", "Unit", "Limit", "Attempts", "Status", "Note",
                                     "Used by causes"], {2: 46, 9: 50, 10: 50})
    for n in names:
        for m in used:
            d, r = defs[m], (res["metrics"].get(n) or {}).get(m) or {}
            sh.row([n, d["label"], m, r.get("v"), d["unit"], _limit(d), r.get("a"), STATUS_LABEL.get(r.get("s", ""), ""),
                    r.get("n") or "", ", ".join(used_by.get(m, []))],
                   {8: r.get("s")}, {4: _fmt(d["unit"]), 7: "#,##0"})
    sh.close()

    # ---------------------------------------------------------------- Daily KPIs
    dk = [k for k in next(iter(next(iter(res["daily"].values()), {}).values()), {}).keys()] if res.get("daily") else []
    sh = _Sheet(wb, "Daily KPIs", ["Date", "Day", "Included", "Cell"] + [f"{defs[k]['label']} ({defs[k]['unit']})"
                                                                        for k in dk if k in defs])
    for d in [x["date"] for x in inp["all_days"]]:
        wd = datetime.strptime(d, "%Y-%m-%d").strftime("%a")
        for n in ["__all__"] + names:
            v = (res["daily"].get(n) or {}).get(d)
            if not v:
                continue
            vals = [d, wd, "yes" if d in sel else "no", "All cells" if n == "__all__" else n]
            st, fm = {}, {}
            for i, k in enumerate(dk):
                vals.append(v[k]["v"])
                st[5 + i], fm[5 + i] = v[k]["s"], _fmt(defs.get(k, {}).get("unit", ""))
            sh.row(vals, st, fm)
    sh.close()

    # ---------------------------------------------------------------- Timing advance
    ta = res.get("ta") or {}
    sh = _Sheet(wb, "Timing advance", ["Cell", "cellRange (km)", "From (km)", "To (km)", "From (% of cellRange)",
                                       "To (% of cellRange)", "RA attempts", "Successful RA", "Success ratio (%)",
                                       "Share of UEs (%)", "Cumulative (%)"])
    for n in names:
        t = ta.get(n)
        if not t:
            continue
        e, rng = t["edges_km"], t["range_km"]
        tot, cum = sum(t["succ"]), 0.0
        for i, (a, s) in enumerate(zip(t["att"], t["succ"])):
            cum += s
            sh.row([n, rng, e[i], e[i + 1], round(100 * e[i] / rng), round(100 * e[i + 1] / rng), a, s,
                    100 * s / a if a else None, 100 * s / tot if tot else None, 100 * cum / tot if tot else None],
                   formats={3: "0.00", 4: "0.00", 7: "#,##0", 8: "#,##0", 9: "0.0", 10: "0.0", 11: "0.0"})
    sh.close()

    sh = _Sheet(wb, "TA by day", ["Cell", "Date", "Included", "Counter"] +
                [f"{a:g}-{b:g} km" for a, b in zip(next(iter(ta.values()))["edges_km"][:-1],
                                                    next(iter(ta.values()))["edges_km"][1:])] if ta else ["Cell"])
    for n in names:
        t = ta.get(n)
        if not t:
            continue
        for d, v in t["days"].items():
            for ctr, key in (("RA attempts", "att"), ("Successful RA", "succ")):
                sh.row([n, d, "yes" if d in sel else "no", ctr] + v[key], formats={5 + i: "#,##0" for i in range(len(v[key]))})
    sh.close()

    # ---------------------------------------------------------------- Counters
    ctrs = sorted({k for n in names for k in (res["counters"].get(n) or {})})
    sh = _Sheet(wb, "Counters", ["Counter"] + names, {1: 40})
    for k in ctrs:
        sh.row([k] + [(res["counters"].get(n) or {}).get(k) for n in names], formats={2 + i: "#,##0" for i in range(len(names))})
    sh.close()

    # ---------------------------------------------------------------- Info
    ws = wb.create_sheet("Info")
    excluded = [x["date"] for x in inp["all_days"] if x["date"] not in sel]
    rows = [("RF Troubleshooting export", ""), ("", ""),
            ("Generated", datetime.now().strftime("%Y-%m-%d %H:%M")),
            ("Data source", inp.get("source", "")),
            ("Period", f"{inp['start']} to {inp['end']}"),
            ("Days used", f"{len(inp['days'])}: {', '.join(inp['days'])}"),
            ("Days excluded", ", ".join(excluded) or "none"),
            ("Cells asked", ", ".join(inp["cells"])),
            ("Not found", ", ".join(res.get("unknown") or []) or "none")]
    rows += [("Note", n) for n in res.get("notes") or []]
    for r in rows:
        ws.append(list(r))
    ws["A1"].font = TITLE_FONT
    ws.append([])
    ws.append(["Metric", "Label", "Unit", "Limit", "Formula"])
    hdr = ws.max_row
    for j in range(1, 6):
        ws.cell(row=hdr, column=j).fill, ws.cell(row=hdr, column=j).font = HEADER_FILL, HEADER_FONT
    for m, d in defs.items():
        ws.append([m, d["label"], d["unit"], _limit(d), d.get("expr") or d.get("kind")])
    for col, w in zip("ABCDE", (28, 50, 14, 18, 80)):
        ws.column_dimensions[col].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def filename(res: dict) -> str:
    i = res["inputs"]
    return f"rf-troubleshooting_{i['start']}_{i['end']}.xlsx"
