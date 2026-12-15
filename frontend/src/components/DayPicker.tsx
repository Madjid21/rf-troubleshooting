import { useEffect, useMemo, useRef, useState } from "react";
import type { Analysis, MetricDef } from "../api";
import { STATUS_LABEL, dayLabel, fmt, isWeekend } from "../format";

interface Props {
  analysis: Analysis;
  defs: Record<string, MetricDef>;
  cell: string;                         // "" = all cells
  busy: boolean;
  onApply: (days: string[]) => void;
}

const SHORT: Record<string, string> = { sssr: "SSSR", sarr: "SARR", hosr: "HOSR" };

/** Which days of the period count in the calculation, with each day's KPIs to spot the bad ones. */
export default function DayPicker({ analysis, defs, cell, busy, onApply }: Props) {
  const all = analysis.inputs.all_days;
  const applied = analysis.inputs.days;
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Set<string>>(new Set(applied));
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => { setDraft(new Set(applied)); }, [applied]);
  useEffect(() => {
    if (!open) return;
    const down = (e: PointerEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("pointerdown", down);
    window.addEventListener("keydown", key);
    return () => { window.removeEventListener("pointerdown", down); window.removeEventListener("keydown", key); };
  }, [open]);

  const daily = analysis.daily[cell || "__all__"] ?? {};
  const kpis = useMemo(() => {
    const first = Object.values(daily)[0];
    return first ? Object.keys(first) : [];
  }, [daily]);
  const withData = all.filter((d) => d.has_data).map((d) => d.date);
  const set = (days: string[]) => setDraft(new Set(days));
  const changed = draft.size !== applied.length || applied.some((d) => !draft.has(d));

  return (
    <div className="days" ref={box}>
      <button type="button" className="days-btn" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen(!open)}>
        <span>Days used</span>
        <b>{applied.length === all.length ? `all ${all.length}` : `${applied.length} of ${all.length}`}</b>
        <span className="caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="days-pop" role="dialog" aria-label="Days used in the calculation">
          <div className="days-quick">
            <button type="button" onClick={() => set(withData)}>All</button>
            <button type="button" onClick={() => set([])}>None</button>
            <button type="button" onClick={() => set(withData.filter((d) => !isWeekend(d)))}>Weekdays</button>
            <button type="button" onClick={() => set(withData.filter(isWeekend))}>Weekend</button>
            <button type="button" onClick={() => set(withData.filter((d) => !draft.has(d)))}>Invert</button>
          </div>
          <p className="days-for">Daily values for <b>{cell || "all cells together"}</b></p>
          <ul>
            {all.map(({ date, has_data }) => {
              const v = daily[date];
              return (
                <li key={date} className={has_data ? "" : "nodata"}>
                  <label>
                    <input type="checkbox" checked={draft.has(date)} disabled={!has_data}
                      onChange={(e) => { const n = new Set(draft); if (e.target.checked) n.add(date); else n.delete(date); setDraft(n); }} />
                    <span className={"dl" + (isWeekend(date) ? " we" : "")}>{dayLabel(date)}</span>
                    <span className="chips">
                      {!has_data ? <span className="chip" data-status="NO_DATA">no data</span> : kpis.map((k) => (
                        <span key={k} className="chip" data-status={v?.[k]?.s ?? "NO_DATA"}
                          title={`${defs[k]?.label ?? k}: ${STATUS_LABEL[v?.[k]?.s ?? "NO_DATA"]}`}>
                          {SHORT[k] ?? k} {fmt(v?.[k]?.v ?? null, defs[k]?.unit)}
                        </span>
                      ))}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
          <div className="days-foot">
            <span>{draft.size} day{draft.size === 1 ? "" : "s"} selected</span>
            <button type="button" className="tb" onClick={() => { setDraft(new Set(applied)); setOpen(false); }}>Cancel</button>
            <button type="button" className="go small" disabled={!draft.size || !changed || busy}
              onClick={() => { onApply(all.map((d) => d.date).filter((d) => draft.has(d))); setOpen(false); }}>
              Apply
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
