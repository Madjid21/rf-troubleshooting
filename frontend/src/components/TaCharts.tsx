import { useEffect, useMemo, useRef, useState } from "react";
import type { TaData } from "../api";
import { dayLabel } from "../format";

/* ECharts (+ echarts-gl for 3D) is loaded only when a timing-advance chart is shown. */
type ECharts = typeof import("echarts");
let loading: Promise<ECharts> | null = null;
function loadCharts(): Promise<ECharts> {
  loading ??= (async () => {
    const echarts = await import("echarts");
    await import("echarts-gl");
    return echarts;
  })();
  return loading;
}

/** Resolve a CSS colour token (light-dark(), var()) to rgb() for the canvas. */
function cssColor(token: string): string {
  const el = document.createElement("span");
  el.style.color = `var(${token})`;
  el.style.display = "none";
  document.body.appendChild(el);
  const c = getComputedStyle(el).color;
  el.remove();
  return c;
}

function palette() {
  return {
    att: cssColor("--series-1"), succ: cssColor("--series-2"), off: cssColor("--series-off"),
    ink: cssColor("--ink"), mute: cssColor("--mute"), line: cssColor("--line"), bg: cssColor("--bg"), soft: cssColor("--soft"),
  };
}

/** Re-render when the OS switches light / dark. */
function useScheme(): string {
  const [s, setS] = useState(() => (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  useEffect(() => {
    const m = matchMedia("(prefers-color-scheme: dark)");
    const f = () => setS(m.matches ? "dark" : "light");
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  return s;
}

const km = (v: number) => (v >= 10 ? v.toFixed(0) : Number(v.toFixed(1)).toString());
const int = (v: number) => Math.round(v).toLocaleString("en-US");
const compact = (v: number) => (v >= 1e6 ? `${Number((v / 1e6).toFixed(1))}M` : v >= 1e3 ? `${Number((v / 1e3).toFixed(1))}k` : `${v}`);

function useChart(build: (echarts: ECharts, el: HTMLDivElement) => import("echarts").EChartsOption | null, deps: unknown[]) {
  const ref = useRef<HTMLDivElement>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let chart: import("echarts").ECharts | null = null;
    let ro: ResizeObserver | null = null;
    let dead = false;
    loadCharts().then((echarts) => {
      if (dead || !ref.current) return;
      const opt = build(echarts, ref.current);
      if (!opt) return;
      chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
      chart.setOption(opt);
      ro = new ResizeObserver(() => chart?.resize());
      ro.observe(ref.current);
    }, (e) => setErr(String(e?.message ?? e)));
    return () => { dead = true; ro?.disconnect(); chart?.dispose(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { ref, err };
}

interface Props { ta: TaData; days: string[] }

export default function TaCharts({ ta, days }: Props) {
  const scheme = useScheme();
  const [z, setZ] = useState<"succ" | "att">("succ");
  const [table, setTable] = useState(false);
  const labels = useMemo(() => ta.edges_km.slice(0, -1).map((e, i) => `${km(e)}–${km(ta.edges_km[i + 1])}`), [ta]);
  const beyond = ta.edges_km.findIndex((e) => e >= ta.range_km - 1e-6);   // first bin at / beyond cellRange
  const totS = ta.succ.reduce((a, b) => a + b, 0);
  const used = new Set(days);
  const dayKeys = Object.keys(ta.days).sort();

  const two = useChart(() => {
    const c = palette();
    const tip = (i: number) => {
      const a = ta.att[i], s = ta.succ[i];
      return `<b>${labels[i]} km</b> (${Math.round((100 * ta.edges_km[i]) / ta.range_km)}–${Math.round((100 * ta.edges_km[i + 1]) / ta.range_km)}% of cellRange)<br>`
        + `RA attempts: <b>${int(a)}</b><br>Successful RA: <b>${int(s)}</b><br>`
        + `Success ratio: <b>${a ? ((100 * s) / a).toFixed(1) : "n/a"}%</b><br>Share of UEs: <b>${totS ? ((100 * s) / totS).toFixed(1) : "n/a"}%</b>`;
    };
    const bar = (name: string, data: number[], color: string) => ({
      name, type: "bar" as const, data, barGap: "12%", barCategoryGap: "28%",
      itemStyle: { color, borderRadius: [4, 4, 0, 0], borderColor: c.bg, borderWidth: 1 },
      emphasis: { focus: "series" as const },
    });
    return {
      animationDuration: 300,
      textStyle: { fontFamily: "IBM Plex Sans, system-ui, sans-serif", color: c.ink },
      legend: { top: 0, left: 0, itemWidth: 12, itemHeight: 12, icon: "roundRect", textStyle: { color: c.ink, fontSize: 12 } },
      grid: { left: 8, right: 12, top: 34, bottom: 8, containLabel: true },
      tooltip: {
        trigger: "axis", axisPointer: { type: "shadow", shadowStyle: { color: c.soft } },
        backgroundColor: c.bg, borderColor: c.line, textStyle: { color: c.ink, fontSize: 12 },
        formatter: (p: unknown) => tip((p as { dataIndex: number }[])[0].dataIndex),
      },
      xAxis: {
        type: "category", data: labels, name: "km from the site", nameLocation: "middle", nameGap: 44,
        nameTextStyle: { color: c.mute, fontSize: 11 },
        axisLabel: { color: c.mute, fontSize: 10.5, rotate: 40, interval: 0 }, axisTick: { show: false },
        axisLine: { lineStyle: { color: c.line } },
      },
      yAxis: {
        type: "value", axisLabel: { color: c.mute, fontSize: 11, formatter: compact },
        splitLine: { lineStyle: { color: c.line, opacity: 0.55 } },
      },
      series: [
        {
          ...bar("RA attempts", ta.att, c.att),
          markArea: beyond > 0 ? {
            silent: true, itemStyle: { color: c.soft },
            label: { show: true, position: "insideTop", color: c.mute, fontSize: 10.5, formatter: "beyond cellRange" },
            data: [[{ xAxis: labels[beyond] }, { xAxis: labels[labels.length - 1] }]],
          } : undefined,
        },
        bar("Successful RA", ta.succ, c.succ),
      ],
    };
  }, [ta, scheme]);

  const three = useChart(() => {
    if (!dayKeys.length) return null;
    const c = palette();
    const color = z === "succ" ? c.succ : c.att;
    const data: { value: [number, number, number]; itemStyle: { color: string } }[] = [];
    dayKeys.forEach((d, y) => ta.days[d][z].forEach((v, x) => {
      data.push({ value: [x, y, v], itemStyle: { color: used.has(d) ? color : c.off } });
    }));
    const axis = {
      axisLine: { lineStyle: { color: c.mute } }, axisLabel: { textStyle: { color: c.mute, fontSize: 10 } },
      splitLine: { lineStyle: { color: c.line, opacity: 0.5 } }, nameTextStyle: { color: c.mute, fontSize: 11 },
    };
    return {
      textStyle: { fontFamily: "IBM Plex Sans, system-ui, sans-serif" },
      tooltip: {
        backgroundColor: c.bg, borderColor: c.line, textStyle: { color: c.ink, fontSize: 12 },
        formatter: (p: unknown) => {
          const [x, y, v] = (p as { value: number[] }).value;
          const d = dayKeys[y];
          return `<b>${dayLabel(d)}</b>${used.has(d) ? "" : " (not used)"}<br>${labels[x]} km<br>`
            + `${z === "succ" ? "Successful RA" : "RA attempts"}: <b>${int(v)}</b>`;
        },
      },
      xAxis3D: { type: "category", data: labels, name: "km", ...axis },
      yAxis3D: { type: "category", data: dayKeys.map(dayLabel), name: "", ...axis },
      zAxis3D: { type: "value", name: "", ...axis, axisLabel: { ...axis.axisLabel, formatter: compact } },
      grid3D: {
        top: -10, boxWidth: 130, boxDepth: Math.max(50, Math.min(110, dayKeys.length * 10)), boxHeight: 62,
        viewControl: { alpha: 22, beta: 36, distance: 168, rotateSensitivity: 1.2, zoomSensitivity: 1.2 },
        light: { main: { intensity: 0.95, alpha: 40, beta: 30 }, ambient: { intensity: 0.5 } },
        axisPointer: { show: false },
      },
      series: [{ type: "bar3D", data, shading: "lambert", bevelSize: 0.15, bevelSmoothness: 2, barSize: 6 }],
    } as unknown as import("echarts").EChartsOption;
  }, [ta, scheme, z, days.join(",")]);

  const nUsed = dayKeys.filter((d) => used.has(d)).length;

  return (
    <div className="ta">
      <div className="ta-h">
        <span>cellRange <b>{km(ta.range_km)} km</b> · {int(totS)} successful RA on the days used</span>
        <button type="button" className="tb" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Hide table" : "Table"}</button>
      </div>
      {two.err ? <p className="err">Chart could not load: {two.err}</p> : <div ref={two.ref} className="chart c2" role="img"
        aria-label="RA attempts and successful RA by distance from the site" />}
      {table && (
        <div className="scroll">
          <table className="ta-t">
            <thead><tr><th>km</th><th>% of cellRange</th><th>RA attempts</th><th>Successful RA</th><th>Success</th><th>Share of UEs</th></tr></thead>
            <tbody>{labels.map((l, i) => (
              <tr key={l} className={i >= beyond && beyond > 0 ? "far" : ""}>
                <td>{l}</td>
                <td>{Math.round((100 * ta.edges_km[i]) / ta.range_km)}–{Math.round((100 * ta.edges_km[i + 1]) / ta.range_km)}%</td>
                <td>{int(ta.att[i])}</td><td>{int(ta.succ[i])}</td>
                <td>{ta.att[i] ? `${((100 * ta.succ[i]) / ta.att[i]).toFixed(1)}%` : "n/a"}</td>
                <td>{totS ? `${((100 * ta.succ[i]) / totS).toFixed(1)}%` : "n/a"}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
      )}
      <div className="ta-h">
        <span>By day · {nUsed} of {dayKeys.length} days used <i className="off-key">grey = not used</i></span>
        <span className="seg mini" role="group" aria-label="3D chart value">
          <button type="button" aria-pressed={z === "succ"} onClick={() => setZ("succ")}>Successful</button>
          <button type="button" aria-pressed={z === "att"} onClick={() => setZ("att")}>Attempts</button>
        </span>
      </div>
      {three.err ? <p className="err">3D chart could not load: {three.err}</p> : <div ref={three.ref} className="chart c3" role="img"
        aria-label="RA by distance and by day, 3D: drag to rotate, scroll to zoom" />}
      <p className="hint">Drag to rotate, scroll to zoom.</p>
    </div>
  );
}
