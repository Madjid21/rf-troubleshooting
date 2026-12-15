# RF Troubleshooting

Paste the worst LTE cells, pick a period, and the troubleshooting tree fills itself from ENIQ counters.

The tree is the 38-cause mind map built from the Ericsson L14B Accessibility, Retainability and Mobility maps:
KPI → failure branch → cause → checks, counters, parameters, action plan.
Every check is computed per cell from the daily counters and judged against a threshold:

| Colour | Meaning |
|---|---|
| red | **Problem**: the value misses the threshold |
| green | **OK** |
| grey | **No data**: counter not reported, too few attempts, or no IRAT table |
| blue | **Info**: computed, no threshold set |
| dashed | **Check by hand**: no counter covers this cause (PCI audit, HW alarms, config, MME pool…) |

After a run the app opens the KPI with the most problems. It also expands the failing branches and causes, so the problem is on screen straight away.
Click a cell on the left to see only that cell. "All cells" shows the worst of each check and how many cells fail it ("2/7").
Clicking a node opens or closes its children. The **Details** button on a cause opens a table of its checks × cells with values and limits, the action plan and the parameters to audit.
"Copy" puts it all on the clipboard as text. "Wide" widens the panel for the charts.

**Days used:** after a run, the "Days used" dropdown lists every day of the period with that day's SSSR / SARR / HOSR. The values are for the selected cell, or for all cells added together. Untick a bad day (an outage, a holiday, a test), or use All / Weekdays / Weekend, then click **Apply**. Every check is recomputed from the remaining days. Changing the days does not query ENIQ again: the counters of a run are kept for 15 minutes (`cache_minutes`). The Troubleshoot button always reads ENIQ afresh.

**Timing advance:** the Poor coverage cause shows where the cell really serves UEs:
average distance, the distance within which 50% and 90% of UEs are, and the % of UEs farther than 5 km (overshooting).
The data comes from `pmRaAttTaDistr` / `pmRaSuccTaDistr`: 12 bins, each a % of the cell's `cellRange`, converted to km with the DIM cellRange.
Its Details panel shows a 2D chart of RA attempts and successful RA by distance, and a 3D chart of the same split by day. Drag the 3D chart to rotate it. Days that are not used show in grey.

**Excel:** the "Excel" button downloads the run as a workbook, using the days you selected. Sheets:
- Summary: one row per cell
- Causes: cells × causes
- Checks: checks × cells
- Checks list: one row per cell and check, filterable
- Daily KPIs
- Timing advance, and TA by day
- Counters
- Info: period, days used and excluded, thresholds and formulas

Status colours match the screen.

## Layout

```
backend/                 FastAPI + pyodbc
  app/main.py            /api/health, /api/tree, /api/resolve, /api/analyze; serves frontend/dist
  app/db.py              EniqSource (ODBC) and an in-memory source for demo/tests
  app/engine.py          cells -> DIM lookup -> counters -> metrics -> status per tree node
  app/metrics.py         safe evaluator for the counter formulas
  app/ta.py              timing advance: bins -> km, average / p50 / p90 distance, far UEs
  app/export.py          Excel workbook of a run
  app/demo.py            synthetic cells with planted faults (used when ENIQ is not configured)
  app/config.yaml        table names, thresholds, minimum attempts      <- tune here
  app/rules/metrics.yaml metric formulas (counters, attempts, units)    <- tune here
  app/rules/tree.yaml    the 38 causes and which checks each one runs   <- tune here
  tests/                 pytest on the demo data
frontend/                React + Vite + TypeScript
```

## Setup

You need Python 3.10+, Node 18+ and, for live data, the **SQL Anywhere 17 ODBC driver** on a machine that can reach ENIQ.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # then fill in ENIQ_HOST, ENIQ_USER, ENIQ_PWD
```

`.env` is git-ignored: credentials never go in the repo.
To try the app without ENIQ, set `DATA_SOURCE=demo` (or leave `ENIQ_HOST` empty). It then serves synthetic cells:
`10001A 10001B 10001C L23_10001X L23_10001Y 10002A 10002B`.
In the demo, 10002A overshoots: its timing advance is far. It also has one bad day: untick it in "Days used" and its SSSR turns green.

```bash
cd frontend
npm install
```

## Run

**Development** (two terminals, hot reload):

```bash
cd backend && uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev          # http://localhost:5173, /api is proxied to :8000
```

**One process** (what you run day to day):

```bash
cd frontend && npm run build
cd backend && uvicorn app.main:app --port 8000      # http://localhost:8000
```

The badge at the top right shows "ENIQ connected" or the connection error.

## How the data is read

- Cell names are matched on `DC.DIM_E_LTE_EUCELL_CELL.EUtranCellId`, using the latest row per cell. This gives the node (`ERBS_ID`), FDD/TDD, carrier, TAC and cell range.
- Daily counters come from `DC.DC_E_ERBS_EUTRANCELLFDD_DAY` / `..TDD_DAY` and from the `_V_DAY` distribution tables (CQI, UL interference, SINR). Handover counters come from `DC.DC_E_ERBS_EUTRANCELLRELATION_DAY`, summed per source cell.
- Counters are summed over the period. `...Max` counters take the maximum. A metric is a ratio of the sums.
- A metric with fewer attempts than `min_attempts` shows **No data** rather than a misleading ratio.
- Failure shares ("58% of drops are UE lost") only count as a problem when their KPI fails (SARR, RRC SR, S1 SR or E-RAB SR, set by `gate:` in `metrics.yaml`). Shares always add up to 100%, so on a healthy cell one of them would always look high.
- Incoming HO rejects (licence, load, admission) are judged on the cell you entered, as the target.
- Timing advance: `ta:` in `config.yaml` sets the bins, `far_km` (5 km) and the cellRange used when the DIM has none.
- "Sleeping cell" counts days the cell was up with zero RRC attempts. "Few setup attempts" compares the cell with the median of the other cells on the same node and carrier.

Change thresholds in `backend/app/config.yaml`, then restart the backend. A `null` threshold shows the value as Info.

## Tests

```bash
cd backend && pytest -q
cd frontend && npm run typecheck && npm run build
```

## Not in v1

Neighbour/target-cell views (which relations fail), 15-minute (RAW) analysis, PRB histograms, IRAT relation counters, and an automatic worst-cell finder.
