import { useEffect, useRef } from "react";
import { createChart, ColorType, type Time } from "lightweight-charts";
import type { StrategyResult } from "../strategy";

function cssVar(name: string, fallback: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

/** Krzywa kapitalu strategii vs kup i trzymaj (start = 100). */
export function EquityChart({ result }: { result: StrategyResult }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!ref.current || !result.equity.length) return;
    const chart = createChart(ref.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: cssVar("--text-muted", "#64748b"), fontFamily: "inherit" },
      grid: { vertLines: { visible: false }, horzLines: { color: cssVar("--grid", "#eef2f6") } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      crosshair: { mode: 0 },
      handleScroll: false,
      handleScale: false,
    });
    const hold = chart.addLineSeries({ color: cssVar("--ps", "#94a3b8"), lineWidth: 2, lineStyle: 2, title: "Kup i trzymaj", priceLineVisible: false });
    hold.setData(result.hold.map((p) => ({ time: p.time as Time, value: p.value })));
    const eq = chart.addAreaSeries({
      lineColor: "#2563eb", topColor: "rgba(37,99,235,.18)", bottomColor: "rgba(37,99,235,0)", lineWidth: 2,
      title: "Strategia", priceLineVisible: false,
    });
    eq.setData(result.equity.map((p) => ({ time: p.time as Time, value: p.value })));
    eq.setMarkers(
      result.trades.flatMap((t) => {
        const m = [{ time: t.entryDate as Time, position: "belowBar" as const, shape: t.side === "long" ? ("arrowUp" as const) : ("arrowDown" as const), color: t.side === "long" ? "#16a34a" : "#dc2626", text: t.side === "long" ? "Kup" : "Short" }];
        if (t.exitDate) m.push({ time: t.exitDate as Time, position: "aboveBar" as const, shape: "square" as const, color: "#64748b", text: "Wyjście" } as never);
        return m;
      }).sort((a, b) => String(a.time).localeCompare(String(b.time))),
    );
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [result]);

  return <div ref={ref} className="chart chart-sm" />;
}
