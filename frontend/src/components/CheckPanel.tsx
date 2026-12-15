import { useState } from "react";
import type { Analysis, Cause, MetricDef } from "../api";
import { STATUS_LABEL, fmt, limit } from "../format";
import TaCharts from "./TaCharts";

interface Props {
  id: string;
  cause: Cause;
  analysis: Analysis;
  defs: Record<string, MetricDef>;
  cell: string;
  onClose: () => void;
  wide: boolean;
  onWide: (w: boolean) => void;
}

export default function CheckPanel({ id, cause, analysis, defs, cell, onClose, wide, onWide }: Props) {
  const [copied, setCopied] = useState("");
  const cells = cell ? analysis.cells.filter((c) => c.name === cell) : analysis.cells;
  const hasTa = cause.checks.some((m) => m.startsWith("ta_"));
  const taCells = cells.filter((c) => analysis.ta[c.name]);
  const [taPick, setTaPick] = useState("");
  const taCell = taCells.find((c) => c.name === taPick)?.name ?? taCells[0]?.name ?? "";

  const copy = () => {
    const lines = [`${cause.name} (${cause.group})`, `Period ${analysis.inputs.start} to ${analysis.inputs.end}`];
    for (const c of cells) {
      const st = analysis.causes[c.name]?.[id];
      lines.push(`\n${c.cell} (${c.node}, ${c.duplex}): ${st ? STATUS_LABEL[st] : "No data"}`);
      for (const m of cause.checks) {
        const r = analysis.metrics[c.name]?.[m];
        lines.push(`  ${defs[m]?.label ?? m}: ${fmt(r?.v ?? null, defs[m]?.unit)} (${limit(defs[m])}) ${r ? STATUS_LABEL[r.s] : ""}${r?.n ? " - " + r.n : ""}`);
      }
    }
    lines.push("\nActions:", ...cause.actions.map((x, i) => `${i + 1}. ${x}`));
    navigator.clipboard.writeText(lines.join("\n")).then(() => setCopied("Copied"), () => setCopied("Copy blocked"))
      .finally(() => setTimeout(() => setCopied(""), 1600));
  };

  return (
    <section className="panel" aria-label={`Details: ${cause.name}`}>
      <header>
        <div>
          <h2>{cause.name}</h2>
          <small>{cause.group}{cell ? ` · ${cell}` : ` · ${cells.length} cells`}</small>
        </div>
        <button type="button" className="tb wide-tb" aria-pressed={wide} onClick={() => onWide(!wide)}
          title="Make the panel wider for the charts">{wide ? "Narrow" : "Wide"}</button>
        <button type="button" className="tb" onClick={copy}>{copied || "Copy"}</button>
        <button type="button" className="tb" aria-label="Close details" onClick={onClose}>✕</button>
      </header>
      {cause.checks.length === 0 ? (
        <p className="manual">No counter check for this cause: verify it by hand (alarms, CM, audit, traces).</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr><th>Check</th><th>Limit</th>{cells.map((c) => <th key={c.name}>{c.cell}</th>)}</tr>
            </thead>
            <tbody>
              {cause.checks.map((m) => (
                <tr key={m}>
                  <td>{defs[m]?.label ?? m}<code>{m}</code></td>
                  <td className="lim">{limit(defs[m])}</td>
                  {cells.map((c) => {
                    const r = analysis.metrics[c.name]?.[m];
                    return (
                      <td key={c.name} className="v" data-status={r?.s ?? "NO_DATA"} title={r?.n || (r?.a != null ? `${r.a.toLocaleString("en-US")} attempts` : "")}>
                        {fmt(r?.v ?? null, defs[m]?.unit)}
                        {r?.n && <small>{r.n}</small>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {hasTa && (
        <>
          <h3 className="ta-title">Timing advance</h3>
          {taCells.length === 0 ? <p className="manual">No timing advance counters (pmRaAttTaDistr / pmRaSuccTaDistr) for {cell || "these cells"}.</p> : (
            <>
              {taCells.length > 1 && (
                <div className="ta-tabs" role="tablist" aria-label="Cell">
                  {taCells.map((c) => (
                    <button key={c.name} type="button" role="tab" aria-selected={c.name === taCell} onClick={() => setTaPick(c.name)}
                      data-status={analysis.metrics[c.name]?.ta_far_pct?.s}>{c.cell}</button>
                  ))}
                </div>
              )}
              <TaCharts key={taCell} ta={analysis.ta[taCell]} days={analysis.inputs.days} />
            </>
          )}
        </>
      )}
      <h3>Action plan</h3>
      <ol>{cause.actions.map((x) => <li key={x}>{x}</li>)}</ol>
      {cause.parameters.length > 0 && <><h3>Parameters to audit</h3><p className="params">{cause.parameters.map((x) => <code key={x}>{x}</code>)}</p></>}
    </section>
  );
}
