import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { Analysis, Health, Status, TreeResponse } from "./api";
import { STATUS_LABEL, parseCells, todayLocal } from "./format";
import Sidebar from "./components/Sidebar";
import TreeView from "./components/TreeView";
import CheckPanel from "./components/CheckPanel";

const LS = "rf-troubleshooting.cells";

export default function App() {
  const [meta, setMeta] = useState<TreeResponse | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [text, setText] = useState(() => localStorage.getItem(LS) ?? "");
  const [start, setStart] = useState(todayLocal(-7));
  const [end, setEnd] = useState(todayLocal(-1));
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [kpiId, setKpiId] = useState("accessibility");
  const [cell, setCell] = useState("");
  const [cause, setCause] = useState<string | null>(null);
  const [autoKey, setAutoKey] = useState("");
  const [exporting, setExporting] = useState(false);
  const [wide, setWide] = useState(false);

  useEffect(() => {
    api.tree().then(setMeta, (e) => setLoadErr(String(e.message ?? e)));
    api.health().then(setHealth, () => setHealth({ ok: false, source: "?", error: "backend not reachable" }));
  }, []);
  useEffect(() => { localStorage.setItem(LS, text); }, [text]);

  const kpi = useMemo(() => meta?.tree.kpis.find((k) => k.id === kpiId) ?? meta?.tree.kpis[0], [meta, kpiId]);

  const run = async () => {
    const cells = parseCells(text);
    if (!cells.length) return;
    setBusy(true);
    setError("");
    try {
      const a = await api.analyze({ cells, start, end, refresh: true });
      setAnalysis(a);
      setCause(null);
      const c = a.cells.length === 1 ? a.cells[0].name : "";
      setCell(c);
      // open the KPI with the most problems
      const worst = [...(meta?.tree.kpis ?? [])].sort((x, y) => (a.all.roots[y.id]?.t ?? 0) - (a.all.roots[x.id]?.t ?? 0))[0];
      if (worst && (a.all.roots[worst.id]?.t ?? 0) > 0) setKpiId(worst.id);
      setAutoKey(`${Date.now()}|${c}`);
      if (a.unknown.length) setError(`Not found in ENIQ: ${a.unknown.join(", ")}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // same cells and period, other days: served from the backend cache (no new ENIQ query)
  const applyDays = async (days: string[]) => {
    if (!analysis) return;
    const i = analysis.inputs;
    setBusy(true);
    setError("");
    try {
      const a = await api.analyze({ cells: i.cells, start: i.start, end: i.end, days });
      setAnalysis(a);
      setAutoKey(`${Date.now()}|${cell}|days`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const exportXlsx = async () => {
    if (!analysis) return;
    const i = analysis.inputs;
    setExporting(true);
    setError("");
    try {
      await api.exportXlsx({ cells: i.cells, start: i.start, end: i.end, days: i.days });
    } catch (e) {
      setError(`Export failed: ${(e as Error).message}`);
    } finally {
      setExporting(false);
    }
  };

  const pickCell = (c: string) => { setCell(c); setAutoKey(`${Date.now()}|${c}`); };
  const pickKpi = (id: string) => { setKpiId(id); setCause(null); setAutoKey(`${Date.now()}|${cell}|${id}`); };

  const rootStatus = (id: string): { s?: Status; t?: string } => {
    if (!analysis) return {};
    if (!cell) { const r = analysis.all.roots[id]; return r ? { s: r.s, t: r.t ? `${r.t}/${r.n}` : STATUS_LABEL[r.s] } : {}; }
    const s = analysis.roots[cell]?.[id];
    return s ? { s, t: STATUS_LABEL[s] } : {};
  };

  if (loadErr) return <div className="fatal"><h1>RF Troubleshooting</h1><p>Could not load the tree from the backend: {loadErr}</p><p>Start it with <code>uvicorn app.main:app</code> in <code>backend/</code>.</p></div>;
  if (!meta || !kpi) return <div className="fatal"><p>Loading…</p></div>;

  const causeObj = cause ? meta.tree.causes[cause] : null;

  return (
    <div className={"app" + (causeObj && analysis ? " with-panel" + (wide ? " wide" : "") : "")}>
      <header className="top">
        <h1>RF Troubleshooting <small>LTE KPI tree</small></h1>
        <nav className="seg" aria-label="KPI">
          {meta.tree.kpis.map((k) => {
            const r = rootStatus(k.id);
            return (
              <button key={k.id} type="button" aria-pressed={k.id === kpi.id} onClick={() => pickKpi(k.id)}>
                {k.title}{r.s && <span className="st" data-status={r.s}>{r.t}</span>}
              </button>
            );
          })}
        </nav>
        <span className={"src" + (health && !health.ok ? " bad" : "")} title={health?.error ?? ""}>
          {health ? (health.ok ? (meta.source === "demo" ? "Demo data" : "ENIQ connected") : `ENIQ: ${health.error ?? "unreachable"}`) : "…"}
        </span>
      </header>
      <Sidebar text={text} setText={setText} start={start} end={end} setStart={setStart} setEnd={setEnd}
        onRun={run} busy={busy} error={error} analysis={analysis} defs={meta.metrics}
        cell={cell} setCell={pickCell} source={meta.source}
        onDays={applyDays} onExport={exportXlsx} exporting={exporting} />
      <main className="main">
        {!analysis && (
          <p className="intro">Paste the worst cells on the left and run: every check in the tree is filled from ENIQ counters.
            <span className="legend"><i data-status="TRIGGERED">Problem</i><i data-status="OK">OK</i><i data-status="NO_DATA">No data</i><i data-status="INFO">Info</i><i data-status="MANUAL">Check by hand</i></span>
          </p>
        )}
        <TreeView tree={meta.tree} kpi={kpi} defs={meta.metrics} analysis={analysis} cell={cell} autoKey={autoKey} onCause={setCause} />
      </main>
      {causeObj && analysis && cause && (
        <CheckPanel id={cause} cause={causeObj} analysis={analysis} defs={meta.metrics} cell={cell} onClose={() => setCause(null)}
          wide={wide} onWide={setWide} />
      )}
    </div>
  );
}
