import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Analysis, Kpi, MetricDef, Tree } from "../api";
import { STATUS_LABEL } from "../format";
import { DEFAULT_OPEN, TNode, buildTree, decorate, nodeStatus } from "../model";

interface Props {
  tree: Tree;
  kpi: Kpi;
  defs: Record<string, MetricDef>;
  analysis: Analysis | null;
  cell: string;                 // "" = all cells
  autoKey: string;              // changes -> re-open the triggered path
  onCause: (causeId: string | null) => void;
}

interface Layout { pos: Record<string, { x: number; y: number }>; sz: Record<string, [number, number]>; W: number; H: number }

const GX = 60, GY = 8, PAD = 24;

function Hl({ text, q }: { text: string; q: string }) {
  if (!q) return <>{text}</>;
  const parts = text.split(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi"));
  return <>{parts.map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : <Fragment key={i}>{p}</Fragment>))}</>;
}

export default function TreeView({ tree, kpi, defs, analysis, cell, autoKey, onCause }: Props) {
  const model = useMemo(() => buildTree(tree, kpi), [tree, kpi]);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [focus, setFocus] = useState(true);
  const [onlyBad, setOnlyBad] = useState(false);
  const [q, setQ] = useState("");
  const [hi, setHi] = useState(0);
  const [cur, setCur] = useState<string | null>(null);
  const [z, setZ] = useState(1);
  const [narrow, setNarrow] = useState(false);

  const stageRef = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const els = useRef(new Map<string, HTMLDivElement>());
  const L = useRef<Layout | null>(null);
  const pending = useRef<{ reveal?: string; keep?: { id: string; top: number; left: number }; center?: string } | null>(null);
  const fitNext = useRef(true);

  const isOpen = useCallback((n: TNode) => (n.id in open ? open[n.id] : DEFAULT_OPEN.has(n.ty)), [open]);
  const status = useCallback((n: TNode) => nodeStatus(n, analysis, cell, kpi), [analysis, cell, kpi]);
  // a branch is worth opening if it failed itself or holds a failed cause (e.g. incoming HO rejects on an OK HO prep SR)
  const bad = useCallback((n: TNode) => status(n) === "TRIGGERED" || (n.ty === "ep" && n.ch.some((c) => status(c) === "TRIGGERED")), [status]);

  // new KPI: reset view state
  useEffect(() => { setOpen({}); setCur(null); setHi(0); fitNext.current = true; }, [model]);

  // new analysis or cell: open the triggered path
  useEffect(() => {
    if (!analysis) return;
    const o: Record<string, boolean> = {};
    let first: string | null = null;
    for (const n of model.flat) {
      if (n.ty === "ep" && bad(n)) {
        o[n.id] = true;
        for (const c of n.ch) if (status(c) === "TRIGGERED") { o[c.id] = true; first = first ?? c.id; }
      }
    }
    setOpen(o);
    setCur(first);
    // a problem was found: show it at full size; otherwise fit the whole tree
    fitNext.current = !first;
    if (first) { setZ(1); pending.current = { center: first }; }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoKey, model]);

  const match = useCallback((n: TNode) => {
    if (!q) return false;
    const t = (n.ty === "lk" ? defs[n.metricId!]?.label ?? n.t : n.t) + " " + (n.code ?? "") + " " + (n.metricId ?? "");
    return t.toLowerCase().includes(q.toLowerCase());
  }, [q, defs]);
  const hits = useMemo(() => model.flat.filter(match), [model, match]);

  const visible = useMemo(() => {
    const out: TNode[] = [];
    const keep = (n: TNode): boolean => {
      if (!onlyBad || !analysis) return true;
      if (n.ty === "ep" || n.ty === "cause") return bad(n);
      if (n.ty === "sec") return n.ch.some(bad);
      return true;
    };
    const v = (n: TNode) => {
      out.push(n);
      if (n.ch.length && isOpen(n)) n.ch.filter(keep).forEach(v);
    };
    v(model.root);
    return out;
  }, [model, isOpen, onlyBad, analysis, bad]);

  // ---------------------------------------------------------------- layout (before paint)
  useLayoutEffect(() => {
    const stage = stageRef.current, wrap = wrapRef.current, canvas = canvasRef.current, svg = svgRef.current;
    if (!stage || !wrap || !canvas || !svg) return;
    if (narrow) {
      L.current = null;
      svg.innerHTML = "";
      wrap.style.cssText = "";
      canvas.style.cssText = "";
      visible.forEach((n) => { const e = els.current.get(n.id); if (e) { e.style.left = ""; e.style.top = ""; } });
    } else {
      const sz: Layout["sz"] = {};
      for (const n of visible) { const e = els.current.get(n.id); sz[n.id] = e ? [e.offsetWidth, e.offsetHeight] : [0, 0]; }
      const colW: number[] = [];
      visible.forEach((n) => { colW[n.d] = Math.max(colW[n.d] || 0, sz[n.id][0]); });
      const colX = [PAD];
      for (let d = 1; d < colW.length; d++) colX[d] = colX[d - 1] + colW[d - 1] + GX;
      const vis = new Set(visible.map((n) => n.id));
      const kids = (n: TNode) => (isOpen(n) ? n.ch.filter((c) => vis.has(c.id)) : []);
      const pos: Layout["pos"] = {};
      const shift = (n: TNode, dy: number) => { pos[n.id].y += dy; kids(n).forEach((c) => shift(c, dy)); };
      const place = (n: TNode, top: number): number => {
        const h = sz[n.id][1];
        pos[n.id] = { x: colX[n.d], y: top };
        const ch = kids(n);
        if (!ch.length) return top + h + GY;
        let t = top;
        ch.forEach((c) => { t = place(c, t); });
        const f = ch[0], l = ch[ch.length - 1];
        let y = (pos[f.id].y + sz[f.id][1] / 2 + pos[l.id].y + sz[l.id][1] / 2) / 2 - h / 2;
        if (y < top) { ch.forEach((c) => shift(c, top - y)); t += top - y; y = top; }
        pos[n.id].y = y;
        return Math.max(t, y + h + GY) + (n.ty === "cause" || n.ty === "ep" ? 10 : 0);
      };
      const H = place(model.root, PAD) + PAD;
      const W = colX[colX.length - 1] + colW[colW.length - 1] + PAD + 40;
      L.current = { pos, sz, W, H };
      visible.forEach((n) => { const e = els.current.get(n.id); if (e) { e.style.left = pos[n.id].x + "px"; e.style.top = pos[n.id].y + "px"; } });
      const onPath = new Set<string>();
      for (let n = cur ? model.idx[cur] : null; n; n = n.p) onPath.add(n.id);
      svg.setAttribute("width", String(W));
      svg.setAttribute("height", String(H));
      svg.innerHTML = visible.filter((n) => n.p && pos[n.p.id]).map((n) => {
        const a = pos[n.p!.id], sa = sz[n.p!.id], b = pos[n.id], sb = sz[n.id];
        const x1 = a.x + sa[0] + (n.p!.ty === "root" ? 0 : 30), y1 = a.y + sa[1] / 2, x2 = b.x, y2 = b.y + sb[1] / 2, mx = (x1 + x2) / 2;
        const st = status(n);
        const cls = [/^(lc|gc)$/.test(n.ty) ? "c" : /^(lp|gp)$/.test(n.ty) ? "p" : /^(la|ga)$/.test(n.ty) ? "a" : /^(lk|gk)$/.test(n.ty) ? "k" : "",
          st === "TRIGGERED" ? "bad" : "", onPath.has(n.id) ? "on" : ""].join(" ");
        const w = [0, 2.4, 2, 1.6, 1.3, 1.1][n.d] ?? 1.1;
        return `<path class="${cls}" stroke-width="${w}" d="M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}"/>`;
      }).join("");
      if (fitNext.current) {
        fitNext.current = false;
        const zz = W > stage.clientWidth ? Math.max(0.45, Math.min(1, (stage.clientWidth - 8) / W)) : 1;
        if (zz !== z) { setZ(zz); return; }
      }
      canvas.style.transform = `scale(${z})`;
      canvas.style.width = W + "px";
      wrap.style.width = W * z + "px";
      wrap.style.height = H * z + "px";
      wrap.style.marginTop = Math.max(0, (stage.clientHeight - H * z) / 2) + "px";
    }
    const p = pending.current;
    pending.current = null;
    if (p?.keep) {
      const e = els.current.get(p.keep.id);
      if (e) { const r = e.getBoundingClientRect(); stage.scrollLeft += r.left - p.keep.left; stage.scrollTop += r.top - p.keep.top; }
    }
    if (p?.reveal) reveal(p.reveal);
    if (p?.center) { const e = els.current.get(p.center); if (e) e.scrollIntoView({ block: "center", inline: "nearest" }); }
  });

  const reveal = (id: string) => {
    const stage = stageRef.current!, Lc = L.current, n = model.idx[id];
    if (!n) return;
    if (!Lc) { els.current.get(id)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); return; }
    let x0 = 1e9, y0 = 1e9, x1 = 0, y1 = 0;
    const walk = (m: TNode) => {
      const p = Lc.pos[m.id], s = Lc.sz[m.id];
      if (!p) return;
      x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + s[0] + 34); y1 = Math.max(y1, p.y + s[1]);
      if (isOpen(m)) m.ch.forEach(walk);
    };
    walk(n);
    const off = parseFloat(wrapRef.current!.style.marginTop) || 0, vw = stage.clientWidth, vh = stage.clientHeight;
    let left = stage.scrollLeft, top: number;
    if ((x1 - x0) * z < vw - 40) left = Math.min(Math.max(left, x1 * z - vw + 24), x0 * z - 24); else left = Lc.pos[id].x * z - 40;
    if ((y1 - y0) * z < vh - 40) top = ((y0 + y1) / 2) * z + off - vh / 2; else top = y0 * z + off - 24;
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    stage.scrollTo({ left: Math.max(0, left), top: Math.max(0, top), behavior: smooth ? "smooth" : "auto" });
  };

  // ---------------------------------------------------------------- narrow / outline mode
  useEffect(() => {
    const s = stageRef.current;
    if (!s) return;
    const ro = new ResizeObserver(() => setNarrow(s.clientWidth < 600));
    ro.observe(s);
    return () => ro.disconnect();
  }, []);

  // ---------------------------------------------------------------- interactions
  const toggle = (id: string) => {
    const n = model.idx[id];
    if (!n || !n.ch.length || n.ty === "root") return;
    const now = !isOpen(n);
    const o = { ...open, [id]: now };
    if (now) {
      if (focus && n.p) n.p.ch.forEach((s) => { if (s !== n && s.ch.length) o[s.id] = false; });
      setCur(id);
      pending.current = { reveal: id };
    } else {
      const r = els.current.get(id)?.getBoundingClientRect();
      if (r) pending.current = { keep: { id, top: r.top, left: r.left } };
      setCur(n.p && n.p.ty !== "root" ? n.p.id : null);
    }
    setOpen(o);
    // expanding / collapsing only shows or hides the children; the Details button opens the panel
  };

  const goHit = (i: number) => {
    if (!hits.length) return;
    const k = (i + hits.length) % hits.length;
    setHi(k);
    const h = hits[k];
    const o = { ...open };
    for (let p = h.p; p; p = p.p) o[p.id] = true;
    setOpen(o);
    setCur(h.id);
    pending.current = { center: h.id };
  };

  useEffect(() => {
    if (q.length < 2) return;
    const o = { ...open };
    hits.forEach((h) => { for (let p = h.p; p; p = p.p) o[p.id] = true; });
    setOpen(o);
    if (hits.length) { setHi(0); setCur(hits[0].id); pending.current = { center: hits[0].id }; }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  // drag to pan, ctrl + wheel to zoom
  const drag = useRef<{ x: number; y: number; l: number; t: number } | null>(null);
  const moved = useRef(false);
  const onPointerDown = (e: React.PointerEvent) => {
    if (narrow || e.pointerType !== "mouse" || e.button !== 0 || (e.target as HTMLElement).closest("button")) return;
    const s = stageRef.current!;
    drag.current = { x: e.clientX, y: e.clientY, l: s.scrollLeft, t: s.scrollTop };
    moved.current = false;
  };
  useEffect(() => {
    const mv = (e: PointerEvent) => {
      const d = drag.current;
      if (!d) return;
      const dx = e.clientX - d.x, dy = e.clientY - d.y;
      if (!moved.current && Math.hypot(dx, dy) < 5) return;
      moved.current = true;
      stageRef.current!.classList.add("drag");
      stageRef.current!.scrollLeft = d.l - dx;
      stageRef.current!.scrollTop = d.t - dy;
    };
    const up = () => {
      if (!drag.current) return;
      drag.current = null;
      stageRef.current?.classList.remove("drag");
      setTimeout(() => { moved.current = false; }, 0);
    };
    window.addEventListener("pointermove", mv);
    window.addEventListener("pointerup", up);
    return () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); };
  }, []);
  useEffect(() => {
    const s = stageRef.current!;
    const wh = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey) || !L.current) return;
      e.preventDefault();
      setZ((zz) => Math.min(2, Math.max(0.3, zz * (e.deltaY < 0 ? 1.1 : 1 / 1.1))));
    };
    s.addEventListener("wheel", wh, { passive: false });
    return () => s.removeEventListener("wheel", wh);
  }, []);

  const fit = () => {
    const s = stageRef.current, Lc = L.current;
    if (!s || !Lc) return;
    setZ(Math.max(0.3, Math.min(1, (s.clientWidth - 8) / Lc.W, Math.max((s.clientHeight - 8) / Lc.H, 0.55))));
  };

  // ---------------------------------------------------------------- render
  const path: TNode[] = [];
  for (let n: TNode | null = (cur && model.idx[cur]) || model.root; n; n = n.p) path.unshift(n);

  const label = (n: TNode) => (n.ty === "lk" ? defs[n.metricId!]?.label ?? n.t : n.t);

  return (
    <div className="treeview">
      <div className="tbar">
        <div className="find" role="search">
          <input value={q} onChange={(e) => setQ(e.target.value.trim().length >= 2 ? e.target.value : e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && q) { e.preventDefault(); goHit(hi + (e.shiftKey ? -1 : 1)); } }}
            type="search" placeholder="Find check, counter, parameter" aria-label="Search the tree" />
          {q.length >= 2 && <span className="hits">{hits.length ? `${hi + 1} / ${hits.length}` : "none"}</span>}
          <button className="ib" type="button" aria-label="Previous match" onClick={() => goHit(hi - 1)}>▲</button>
          <button className="ib" type="button" aria-label="Next match" onClick={() => goHit(hi + 1)}>▼</button>
        </div>
        <div className="tools">
          <button type="button" aria-pressed={onlyBad} disabled={!analysis} onClick={() => setOnlyBad(!onlyBad)}
            title="Show only failure branches and causes with a problem">Problems only</button>
          <button type="button" aria-pressed={focus} onClick={() => setFocus(!focus)} title="Opening a branch closes its open siblings">One branch</button>
          <button type="button" onClick={() => { const o: Record<string, boolean> = {}; model.flat.forEach((n) => { if (n.ch.length) o[n.id] = true; }); setOpen(o); fitNext.current = true; }}>Expand all</button>
          <button type="button" onClick={() => { setOpen({}); setCur(null); fitNext.current = true; stageRef.current?.scrollTo(0, 0); }}>Collapse</button>
          {!narrow && <>
            <button type="button" aria-label="Zoom out" onClick={() => setZ((v) => Math.max(0.3, v / 1.2))}>−</button>
            <button type="button" onClick={fit}>Fit</button>
            <button type="button" aria-label="Zoom in" onClick={() => setZ((v) => Math.min(2, v * 1.2))}>+</button>
          </>}
        </div>
      </div>
      <nav className="crumbs" aria-label="Current path">
        {path.map((p, i) => (
          <Fragment key={p.id}>
            {i > 0 && <span>›</span>}
            <a tabIndex={0} onClick={() => { setCur(p.id === "n" ? null : p.id); pending.current = { reveal: p.id }; setOpen({ ...open }); }}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLElement).click(); }}>{label(p)}</a>
          </Fragment>
        ))}
      </nav>
      <div ref={stageRef} className={"stage" + (narrow ? " ol" : "")} onPointerDown={onPointerDown}>
        <div ref={wrapRef} className="wrap">
          <div ref={canvasRef} className="canvas">
            <svg ref={svgRef} className="links" />
            {visible.map((n) => {
              const deco = decorate(n, kpi, analysis, cell, defs);
              const has = n.ch.length > 0, op = has && isOpen(n);
              const cls = ["node", n.ty, has ? "has" : "", op ? "open" : "", match(n) ? "hit" : "", n.id === cur ? "cur" : ""].filter(Boolean).join(" ");
              return (
                <div key={n.id} ref={(e) => { if (e) els.current.set(n.id, e); else els.current.delete(n.id); }}
                  className={cls} data-status={deco.status} style={{ ["--d" as string]: n.d }}
                  role={has && n.ty !== "root" ? "button" : undefined} tabIndex={has && n.ty !== "root" ? 0 : undefined}
                  aria-expanded={has && n.ty !== "root" ? op : undefined}
                  onClick={() => { if (!moved.current && has) toggle(n.id); }}
                  onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && has) { e.preventDefault(); toggle(n.id); } }}>
                  {n.ty === "la" && <b className="num">{n.i}</b>}
                  <span className="t"><Hl text={label(n)} q={q.length >= 2 ? q : ""} /></span>
                  {n.sub && <small>{n.sub}</small>}
                  {n.code && <code><Hl text={n.code} q={q.length >= 2 ? q : ""} /></code>}
                  {deco.lines && deco.lines.length > 0 && (
                    <ul className="vals">{deco.lines.map((l) => (
                      <li key={l.label} data-status={l.status}><span>{l.label}</span><b>{l.value}</b></li>))}</ul>
                  )}
                  {deco.value && <span className="val">{deco.value}</span>}
                  {/^g/.test(n.ty) && <small className="cnt">{n.ch.length}</small>}
                  {deco.status && (n.ty === "cause" || n.ty === "ep" || n.ty === "root") &&
                    <span className="st" data-status={deco.status}>{deco.badge ?? STATUS_LABEL[deco.status]}</span>}
                  {n.ty === "cause" && analysis && (
                    <button type="button" className="det" title="Open the check details of this cause"
                      onPointerDown={(e) => e.stopPropagation()}
                      onKeyDown={(e) => e.stopPropagation()}
                      onClick={(e) => { e.stopPropagation(); pending.current = { reveal: n.id }; onCause(n.causeId!); setCur(n.id); }}>
                      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 3h12M2 8h12M2 13h7" /></svg>Details
                    </button>
                  )}
                  {has && n.ty !== "root" && <span className="tog">{op ? "−" : n.ch.length}</span>}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
