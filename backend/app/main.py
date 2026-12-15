"""FastAPI service for the troubleshooting tree.

    uvicorn app.main:app --reload            (from backend/)

GET  /api/health    data source and whether it answers
GET  /api/tree      the tree (KPIs, branches, causes) and the metric definitions
POST /api/resolve   {"cells": [...]} -> node, FDD/TDD, carrier of each cell
POST /api/analyze   {"cells": [...], "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"} -> every check per cell
"""
from __future__ import annotations

import logging
import threading
from datetime import date
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import Config
from .engine import Engine, load_tree
from .metrics import MetricLib

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:  # optional
    pass

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rf")

app = FastAPI(title="RF troubleshooting", version="1.0")
_engine: Optional[Engine] = None
_lock = threading.Lock()


def engine() -> Engine:
    global _engine
    with _lock:
        if _engine is None:
            cfg = Config()
            kind = cfg.data_source()
            if kind == "demo":
                from .demo import demo_source

                source = demo_source()
            else:
                from .db import EniqSource

                source = EniqSource(cfg.connection())
            _engine = Engine(source, cfg, MetricLib(), load_tree())
            log.info("data source: %s", source.name)
        return _engine


class CellsIn(BaseModel):
    cells: List[str] = Field(..., min_length=1)


class AnalyzeIn(CellsIn):
    start: Optional[date] = None
    end: Optional[date] = None
    days: Optional[List[str]] = None   # YYYY-MM-DD days of the period to use; None = every day
    refresh: bool = False              # True: read ENIQ again instead of the cached counters


@app.get("/api/health")
def health():
    try:
        eng = engine()
    except Exception as exc:
        return {"ok": False, "source": Config.data_source(), "error": str(exc)}
    ok, err = True, ""
    if eng.source.name == "eniq":
        try:
            ok = bool(eng.source.columns(eng.cfg.tables["dim_cell"]))
            err = "" if ok else "cannot read the DIM table"
        except Exception as exc:
            ok, err = False, str(exc)
    return {"ok": ok, "source": eng.source.name, "error": err}


@app.get("/api/tree")
def tree():
    eng = engine()
    return {"tree": eng.tree, "metrics": eng.metric_defs(), "source": eng.source.name}


@app.post("/api/resolve")
def resolve(body: CellsIn):
    try:
        found, unknown = engine().resolve(body.cells)
    except Exception as exc:
        log.exception("resolve failed")
        raise HTTPException(502, f"database error: {exc}")
    return {"found": found, "unknown": unknown}


def _run(body: AnalyzeIn) -> dict:
    try:
        return engine().analyze(body.cells, body.start, body.end, body.days, body.refresh)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        log.exception("analyze failed")
        raise HTTPException(502, f"database error: {exc}")


@app.post("/api/analyze")
def analyze(body: AnalyzeIn):
    return _run(body)


@app.post("/api/export")
def export(body: AnalyzeIn):
    """The same analysis as an Excel workbook (served from the cached counters when the run is recent)."""
    from .export import build_workbook, filename

    res = _run(body)
    eng = engine()
    data = build_workbook(res, eng.tree, eng.metric_defs())
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename(res)}"'})


# Production: serve the built React app (frontend/dist) from the same process.
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
