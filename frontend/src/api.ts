export type Status = "TRIGGERED" | "OK" | "NO_DATA" | "INFO" | "MANUAL";

export interface Entry { id: string; title: string; code: string; metrics: string[]; causes: string[] }
export interface Section { title: string; entries: Entry[] }
export interface Kpi { id: string; key: string; title: string; sub: string; metrics: string[]; sections: Section[] }
export interface Cause {
  name: string; group: string; kpis: string[]; seen: string[];
  counters: string[]; parameters: string[]; actions: string[]; checks: string[];
}
export interface Tree { kpis: Kpi[]; causes: Record<string, Cause> }
export interface MetricDef { label: string; unit: string; better: "high" | "low"; threshold: number | null; expr: string | null; kind: string }
export interface TreeResponse { tree: Tree; metrics: Record<string, MetricDef>; source: string }

/** One judged metric: value, attempts, status, note. */
export interface MetricResult { v: number | null; a: number | null; s: Status; n: string }
export interface Roll { s: Status; t: number; n: number }
export interface CellInfo {
  name: string; cell: string; node: string; duplex: "FDD" | "TDD"; layer: string;
  tac: number | null; cellRange: number | null; ndays: number; n_triggered: number;
}
export interface DayInfo { date: string; has_data: boolean }
export interface DailyValue { v: number | null; s: Status }
/** Timing advance of one cell: 12 distance bins; totals over the selected days, plus every day of the period. */
export interface TaData {
  range_km: number;
  edges_km: number[];
  att: number[];
  succ: number[];
  days: Record<string, { att: number[]; succ: number[] }>;
}
export interface Analysis {
  inputs: { cells: string[]; start: string; end: string; source: string; days: string[]; all_days: DayInfo[] };
  notes: string[];
  unknown: string[];
  cells: CellInfo[];
  metrics: Record<string, Record<string, MetricResult>>;
  causes: Record<string, Record<string, Status>>;
  entries: Record<string, Record<string, Status>>;
  roots: Record<string, Record<string, Status>>;
  counters: Record<string, Record<string, number>>;
  /** cell name or "__all__" -> date -> KPI -> value */
  daily: Record<string, Record<string, Record<string, DailyValue>>>;
  ta: Record<string, TaData>;
  all: { causes: Record<string, Roll>; entries: Record<string, Roll>; roots: Record<string, Roll> };
}
export interface Health { ok: boolean; source: string; error?: string }

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      if (j && j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch { /* not json */ }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export interface RunArgs { cells: string[]; start: string; end: string; days?: string[]; refresh?: boolean }

export const api = {
  health: () => call<Health>("/api/health"),
  tree: () => call<TreeResponse>("/api/tree"),
  analyze: (a: RunArgs) => call<Analysis>("/api/analyze", a),
  /** Downloads the analysis as an Excel workbook. */
  async exportXlsx(a: RunArgs): Promise<void> {
    const res = await fetch("/api/export", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(a),
    });
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try { const j = await res.json(); if (j?.detail) msg = String(j.detail); } catch { /* not json */ }
      throw new Error(msg);
    }
    const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "rf-troubleshooting.xlsx";
    const url = URL.createObjectURL(await res.blob());
    const a2 = document.createElement("a");
    a2.href = url;
    a2.download = name;
    document.body.appendChild(a2);
    a2.click();
    a2.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
};
