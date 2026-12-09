import type { Analysis, MetricDef } from "../api";
import { fmt, parseCells } from "../format";

interface Props {
  text: string;
  setText: (v: string) => void;
  start: string;
  end: string;
  setStart: (v: string) => void;
  setEnd: (v: string) => void;
  onRun: () => void;
  busy: boolean;
  error: string;
  analysis: Analysis | null;
  defs: Record<string, MetricDef>;
  cell: string;
  setCell: (c: string) => void;
  source: string;
}

export default function Sidebar(p: Props) {
  const n = parseCells(p.text).length;
  const a = p.analysis;
  const chips = ["sssr", "sarr", "hosr"];
  return (
    <aside className="side">
      <form className="run" onSubmit={(e) => { e.preventDefault(); p.onRun(); }}>
        <label htmlFor="cells">Cells to troubleshoot</label>
        <textarea id="cells" value={p.text} onChange={(e) => p.setText(e.target.value)} rows={5} spellCheck={false}
          placeholder={"Paste cell names, one per line or separated by commas\n42675M\nL23_42675X"} />
        <div className="dates">
          <label>From<input id="start" type="date" value={p.start} max={p.end} onChange={(e) => p.setStart(e.target.value)} /></label>
          <label>To<input id="end" type="date" value={p.end} min={p.start} onChange={(e) => p.setEnd(e.target.value)} /></label>
        </div>
        <button className="go" type="submit" disabled={p.busy || !n}>
          {p.busy ? "Reading ENIQ…" : n ? `Troubleshoot ${n} cell${n > 1 ? "s" : ""}` : "Troubleshoot"}
        </button>
        {p.source === "demo" && (
          <p className="hint">Demo data (no ENIQ configured). Try{" "}
            <button type="button" className="link" onClick={() => p.setText("10001A\n10001B\n10001C\nL23_10001X\nL23_10001Y\n10002A\n10002B")}>the demo cells</button>.
          </p>
        )}
        {p.error && <p className="err" role="alert">{p.error}</p>}
      </form>

      {a && (
        <div className="cells">
          <div className="cells-h">
            <span>{a.cells.length} cell{a.cells.length === 1 ? "" : "s"} · {a.inputs.start} to {a.inputs.end}</span>
          </div>
          <ul>
            <li>
              <button type="button" className="row" aria-pressed={p.cell === ""} onClick={() => p.setCell("")}>
                <span className="nm">All cells</span>
                <span className="meta">worst of each check</span>
              </button>
            </li>
            {a.cells.map((c) => {
              const m = a.metrics[c.name] || {};
              return (
                <li key={c.name}>
                  <button type="button" className="row" aria-pressed={p.cell === c.name} onClick={() => p.setCell(c.name)}>
                    <span className="nm">{c.cell}</span>
                    {c.n_triggered > 0 ? <span className="nb">{c.n_triggered}</span> : <span className="nb ok">0</span>}
                    <span className="meta">{c.node} · {c.duplex}{c.layer ? ` · ${c.layer}` : ""}</span>
                    <span className="chips">
                      {chips.map((id) => (
                        <span key={id} className="chip" data-status={m[id]?.s ?? "NO_DATA"} title={p.defs[id]?.label}>
                          {shortName(id)} {fmt(m[id]?.v ?? null, p.defs[id]?.unit)}
                        </span>
                      ))}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          {(a.notes.length > 0) && <ul className="notes">{a.notes.map((x) => <li key={x}>{x}</li>)}</ul>}
        </div>
      )}
    </aside>
  );
}

function shortName(id: string): string {
  return ({ sssr: "SSSR", rrc_sr: "RRC", s1_sr: "S1", erab_sr: "E-RAB", sarr: "SARR", drop_share_enb: "eNB", hosr: "HOSR",
    hosr_intra: "Intra", hosr_inter: "Inter" } as Record<string, string>)[id] ?? id;
}
