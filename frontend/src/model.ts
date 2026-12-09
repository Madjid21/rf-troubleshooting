import type { Analysis, Kpi, MetricDef, Status, Tree } from "./api";
import { fmt, limit } from "./format";

export type NodeType = "root" | "sec" | "ep" | "cause" | "gk" | "gc" | "gp" | "ga" | "lk" | "lc" | "lp" | "la";

export interface TNode {
  id: string;
  ty: NodeType;
  t: string;
  sub?: string;
  code?: string;
  i?: number;
  d: number;
  p: TNode | null;
  ch: TNode[];
  causeId?: string;
  entryId?: string;
  metricId?: string;
  counter?: string;
}

/** Build the static tree of one KPI. Ids are paths ("n.0.1.3"), stable while the KPI stays the same. */
export function buildTree(tree: Tree, kpi: Kpi): { root: TNode; flat: TNode[]; idx: Record<string, TNode> } {
  const mk = (n: Omit<TNode, "id" | "d" | "p" | "ch"> & { ch?: Omit<TNode, "id" | "d" | "p">[] }): any => n;
  const causeNode = (cid: string) => {
    const c = tree.causes[cid];
    const ch: any[] = [];
    if (c.checks.length) ch.push(mk({ t: "Checks", ty: "gk", ch: c.checks.map((m) => mk({ t: m, ty: "lk", metricId: m })) }));
    if (c.counters.length) ch.push(mk({ t: "Counters", ty: "gc", ch: c.counters.map((x) => mk({ t: x, ty: "lc", counter: x })) }));
    if (c.parameters.length) ch.push(mk({ t: "Parameters", ty: "gp", ch: c.parameters.map((x) => mk({ t: x, ty: "lp" })) }));
    ch.push(mk({ t: "Action plan", ty: "ga", ch: c.actions.map((x, i) => mk({ t: x, ty: "la", i: i + 1 })) }));
    return mk({ t: c.name, sub: c.group, ty: "cause", causeId: cid, ch });
  };
  const raw = mk({
    t: kpi.title, sub: kpi.sub, ty: "root",
    ch: kpi.sections.map((s) => mk({
      t: s.title, ty: "sec",
      ch: s.entries.map((e) => mk({ t: e.title, code: e.code, ty: "ep", entryId: e.id, ch: e.causes.map(causeNode) })),
    })),
  });
  const flat: TNode[] = [];
  const idx: Record<string, TNode> = {};
  const walk = (n: any, id: string, d: number, p: TNode | null): TNode => {
    const node: TNode = { ...n, id, d, p, ch: [] };
    flat.push(node);
    idx[id] = node;
    node.ch = (n.ch || []).map((c: any, i: number) => walk(c, `${id}.${i}`, d + 1, node));
    return node;
  };
  const root = walk(raw, "n", 0, null);
  return { root, flat, idx };
}

export const DEFAULT_OPEN = new Set<NodeType>(["root", "sec", "gk", "ga"]);

export interface Deco {
  status?: Status;
  badge?: string;        // "2/7" in all-cells mode
  lines?: { label: string; value: string; status: Status }[];
  value?: string;        // inline value on a leaf
}

/** Status and values of a node for the selected cell ("" = all cells). */
export function decorate(n: TNode, kpi: Kpi, a: Analysis | null, cell: string, defs: Record<string, MetricDef>): Deco {
  if (!a) return {};
  const all = !cell;
  const mres = (m: string) => (all ? undefined : a.metrics[cell]?.[m]);
  const metricLines = (ids: string[]) => all ? undefined : ids.map((m) => {
    const r = mres(m);
    return { label: defs[m]?.label ?? m, value: r ? fmt(r.v, defs[m]?.unit) : "n/a", status: (r?.s ?? "NO_DATA") as Status };
  });
  switch (n.ty) {
    case "root": {
      if (all) { const r = a.all.roots[kpi.id]; return r ? { status: r.s, badge: r.t ? `${r.t}/${r.n}` : undefined } : {}; }
      return { status: a.roots[cell]?.[kpi.id], lines: metricLines(kpi.metrics) };
    }
    case "ep": {
      const e = kpi.sections.flatMap((s) => s.entries).find((x) => x.id === n.entryId)!;
      if (all) { const r = a.all.entries[e.id]; return r ? { status: r.s, badge: r.t ? `${r.t}/${r.n}` : undefined } : {}; }
      return { status: a.entries[cell]?.[e.id], lines: metricLines(e.metrics) };
    }
    case "cause": {
      if (all) { const r = a.all.causes[n.causeId!]; return r ? { status: r.s, badge: r.t ? `${r.t}/${r.n}` : undefined } : {}; }
      return { status: a.causes[cell]?.[n.causeId!] };
    }
    case "lk": {
      const d = defs[n.metricId!];
      if (all) {
        const vals = a.cells.map((c) => a.metrics[c.name]?.[n.metricId!]).filter(Boolean);
        const t = vals.filter((r) => r!.s === "TRIGGERED").length;
        const st: Status = t ? "TRIGGERED" : vals.some((r) => r!.s === "OK") ? "OK" : vals.some((r) => r!.s === "INFO") ? "INFO" : "NO_DATA";
        return { status: st, value: t ? `${t}/${vals.length} cells · ${limit(d)}` : limit(d) };
      }
      const r = mres(n.metricId!);
      return { status: r?.s ?? "NO_DATA", value: `${r ? fmt(r.v, d?.unit) : "n/a"}  ·  ${limit(d)}` };
    }
    case "lc": {
      if (all) return {};
      const v = a.counters[cell]?.[n.counter!];
      return { value: v === undefined ? "–" : fmt(v, "count") };
    }
    default:
      return {};
  }
}

export function nodeStatus(n: TNode, a: Analysis | null, cell: string, kpi: Kpi): Status | undefined {
  if (!a) return undefined;
  if (n.ty === "cause") return cell ? a.causes[cell]?.[n.causeId!] : a.all.causes[n.causeId!]?.s;
  if (n.ty === "ep") return cell ? a.entries[cell]?.[n.entryId!] : a.all.entries[n.entryId!]?.s;
  if (n.ty === "root") return cell ? a.roots[cell]?.[kpi.id] : a.all.roots[kpi.id]?.s;
  return undefined;
}
