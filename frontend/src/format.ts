import type { MetricDef, Status } from "./api";

export function fmt(v: number | null | undefined, unit = ""): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "n/a";
  if (unit.startsWith("%")) return `${v.toFixed(2)}%`;
  if (unit === "dBm" || unit === "dB") return `${v.toFixed(1)} ${unit}`;
  if (unit === "CQI") return v.toFixed(1);
  if (unit === "ratio") return `× ${v.toFixed(2)}`;
  if (unit === "per day") return `${v.toFixed(1)}/day`;
  if (unit === "days") return `${v.toFixed(0)} d`;
  if (unit === "km") return `${v.toFixed(2)} km`;
  if (Math.abs(v) >= 100) return Math.round(v).toLocaleString("en-US");
  return Number(v.toPrecision(3)).toString();
}

export function limit(d: MetricDef | undefined): string {
  if (!d || d.threshold === null) return "info";
  return `${d.better === "high" ? "≥" : "≤"} ${fmt(d.threshold, d.unit)}`;
}

export const STATUS_LABEL: Record<Status, string> = {
  TRIGGERED: "Problem", OK: "OK", NO_DATA: "No data", INFO: "Info", MANUAL: "Check by hand",
};

export function todayLocal(offsetDays = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function parseCells(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean))];
}

/** "Mon 07 Dec" for a YYYY-MM-DD day (read as a calendar date, no time zone shift). */
export function dayLabel(d: string): string {
  const [y, m, dd] = d.split("-").map(Number);
  const dt = new Date(y, m - 1, dd);
  return dt.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short" });
}

export function isWeekend(d: string): boolean {
  const [y, m, dd] = d.split("-").map(Number);
  const w = new Date(y, m - 1, dd).getDay();
  return w === 0 || w === 6;
}
