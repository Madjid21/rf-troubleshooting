"""Data sources. Both expose:

    columns(table) -> set of column names (empty when the table does not exist)
    fetch(table, columns, filters, time_col, start, end, max_index) -> DataFrame of the columns that exist

EniqSource    live ENIQ (Sybase IQ) through pyodbc and the SQL Anywhere ODBC driver
MemorySource  pandas DataFrames in a dict (demo data and tests)
"""
from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional, Sequence

import pandas as pd

log = logging.getLogger(__name__)

IN_CHUNK = 400  # max values in one SQL IN (...) list


def _day(v) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return pd.Timestamp(v).date()


class Source:
    name = "source"

    def columns(self, table: str) -> set:
        raise NotImplementedError

    def fetch(self, table: str, columns: Iterable[str], filters: Optional[Dict[str, Sequence]] = None,
              time_col: Optional[str] = None, start=None, end=None,
              max_index: Optional[int] = None) -> pd.DataFrame:
        raise NotImplementedError


class MemorySource(Source):
    name = "memory"

    def __init__(self, tables: Dict[str, pd.DataFrame], name: str = "memory"):
        self.tables = {k.upper(): v for k, v in tables.items()}
        self.name = name

    def columns(self, table):
        df = self.tables.get((table or "").upper())
        return set(df.columns) if df is not None else set()

    def fetch(self, table, columns, filters=None, time_col=None, start=None, end=None, max_index=None):
        df = self.tables.get((table or "").upper())
        cols = [c for c in dict.fromkeys(columns) if df is not None and c in df.columns]
        if df is None or not cols:
            return pd.DataFrame(columns=cols)
        mask = pd.Series(True, index=df.index)
        for col, vals in (filters or {}).items():
            if col in df.columns:
                mask &= df[col].astype(str).isin([str(v) for v in vals])
        if time_col and time_col in df.columns:
            t = pd.to_datetime(df[time_col]).dt.date
            if start:
                mask &= t >= _day(start)
            if end:
                mask &= t <= _day(end)
        if max_index is not None and "DCVECTOR_INDEX" in df.columns:
            mask &= df["DCVECTOR_INDEX"] <= max_index
        return df.loc[mask, cols].reset_index(drop=True)


class EniqSource(Source):
    """Live ENIQ. The connection opens on first use and reopens once after an error."""

    name = "eniq"

    def __init__(self, conn: Dict[str, str]):
        missing = [k for k in ("host", "user", "password") if not conn.get(k)]
        if missing:
            raise ValueError("ENIQ connection not configured: set " +
                             ", ".join("ENIQ_" + {"host": "HOST", "user": "USER", "password": "PWD"}[k] for k in missing))
        self.conn_cfg = conn
        self._conn = None
        self._cols: Dict[str, set] = {}
        self._lock = threading.Lock()

    def _connect(self):
        import pyodbc  # only needed for live ENIQ

        c = self.conn_cfg
        self._conn = pyodbc.connect(
            f"DRIVER={{{c['driver']}}};HOST={c['host']}:{c['port']};DBN={c['database']};UID={c['user']};PWD={c['password']};",
            timeout=15,
        )
        return self._conn

    def _query(self, sql: str, params: List) -> pd.DataFrame:
        with self._lock:
            for attempt in (1, 2):
                try:
                    conn = self._conn or self._connect()
                    cur = conn.cursor()
                    cur.execute(sql, params)
                    cols = [d[0] for d in cur.description]
                    rows = cur.fetchall()
                    return pd.DataFrame.from_records([tuple(r) for r in rows], columns=cols)
                except Exception:
                    self._conn = None
                    if attempt == 2:
                        raise
                    log.warning("ENIQ query failed, reconnecting", exc_info=True)
        raise RuntimeError("unreachable")

    def columns(self, table):
        if not table:
            return set()
        key = table.upper()
        if key not in self._cols:
            try:
                df = self._query(f"SELECT TOP 1 * FROM {table} WHERE 1 = 0", [])
                self._cols[key] = set(df.columns)
            except Exception as exc:
                log.warning("table %s not available: %s", table, exc)
                self._cols[key] = set()
        return self._cols[key]

    def fetch(self, table, columns, filters=None, time_col=None, start=None, end=None, max_index=None):
        have = self.columns(table)
        cols = [c for c in dict.fromkeys(columns) if c in have]
        if not cols:
            return pd.DataFrame(columns=cols)
        where, params = [], []
        if time_col and time_col in have:
            day_col = time_col == "DATE_ID"
            if start:
                where.append(f"{time_col} >= ?")
                params.append(_day(start) if day_col else datetime.combine(_day(start), datetime.min.time()))
            if end:
                if day_col:
                    where.append(f"{time_col} <= ?")
                    params.append(_day(end))
                else:
                    where.append(f"{time_col} < ?")
                    params.append(datetime.combine(_day(end) + timedelta(days=1), datetime.min.time()))
        if max_index is not None and "DCVECTOR_INDEX" in have:
            where.append("DCVECTOR_INDEX <= ?")
            params.append(int(max_index))
        flt = {k: [str(v) for v in vals] for k, vals in (filters or {}).items() if k in have}
        key = max(flt, key=lambda k: len(flt[k])) if flt else None
        chunks = [flt[key][i:i + IN_CHUNK] for i in range(0, len(flt[key]), IN_CHUNK)] if key else [None]
        frames = []
        for chunk in chunks or [[]]:
            w, p = list(where), list(params)
            for k, vals in flt.items():
                vals = chunk if k == key else vals
                if not vals:
                    w.append("1 = 0")
                    continue
                w.append(f"{k} IN ({', '.join('?' * len(vals))})")
                p.extend(vals)
            sql = f"SELECT {', '.join(cols)} FROM {table}" + (" WHERE " + " AND ".join(w) if w else "")
            log.debug("%s %s", sql, p)
            frames.append(self._query(sql, p))
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=cols)
