import { useEffect, useRef, useState } from "react";
import {
  createChart,
  ColorType,
  type IChartApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { Candle, Level, Signal } from "../data";
import { LEVEL_LABEL, stanceByDay, stanceChanges } from "../data";

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

interface Props {
  candles: Candle[];
  signals: Signal[];
  selectedVideo?: string | null;
  onSelect?: (s: Signal) => void;
  levels?: Level[]; // poziomy z wybranego (lub ostatniego) filmu - rysowane jako linie
}

const LEVEL_COLOR: Record<Level["type"], string> = {
  target: "#2563eb", support: "#16a34a", resistance: "#dc2626", stop: "#9333ea", entry: "#f59e0b",
};

interface Band { left: number; width: number; up: boolean }

/** Wykres swiecowy; tlo pomalowane wg stanowiska autora (zielone = "kup", czerwone = "sprzedaj"). */
export function PriceChart({ candles, signals, selectedVideo, onSelect, levels }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const [bands, setBands] = useState<Band[]>([]);

  useEffect(() => {
    if (!ref.current) return;
    const text = cssVar("--text-muted") || "#64748b";
    const grid = cssVar("--grid") || "#e2e8f0";

    const chart = createChart(ref.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: text, fontFamily: "inherit" },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.08 } },
      timeScale: { borderVisible: false },
      crosshair: { mode: 0 },
    });
    chartRef.current = chart;

    const hasOhlc = candles.every((c) => c.open != null && c.high != null && c.low != null);
    const series = hasOhlc
      ? chart.addCandlestickSeries({
          upColor: "#22c55e",
          downColor: "#ef4444",
          borderVisible: false,
          wickUpColor: "#22c55e",
          wickDownColor: "#ef4444",
        })
      : chart.addLineSeries({ color: "#3b82f6", lineWidth: 2 });

    if (hasOhlc) {
      series.setData(
        candles.map((c) => ({ time: c.time as Time, open: c.open!, high: c.high!, low: c.low!, close: c.close })),
      );
    } else {
      series.setData(candles.map((c) => ({ time: c.time as Time, value: c.close })));
    }

    // Markery tylko przy zmianach stanowiska (z data), zeby nie zasmiecac wykresu
    const changes = stanceChanges(signals).filter((x) => x.entryDate).sort((a, b) => a.entryDate!.localeCompare(b.entryDate!));
    const markers: SeriesMarker<Time>[] = changes.map((x) => {
      const buy = x.score > 0;
      const d = new Date(x.publishedAt).toLocaleDateString("pl-PL", { day: "numeric", month: "short" });
      return {
        time: x.entryDate as Time,
        position: buy ? "belowBar" : "aboveBar",
        shape: buy ? "arrowUp" : "arrowDown",
        color: buy ? "#15803d" : "#b91c1c",
        size: 1.5,
        text: `${buy ? "kup" : "sprzedaj"} ${d}`,
        id: x.videoId,
      };
    });
    series.setMarkers(markers);
    for (const l of levels ?? []) {
      series.createPriceLine({
        price: l.price, color: LEVEL_COLOR[l.type], lineWidth: 1, lineStyle: 2, axisLabelVisible: true,
        title: LEVEL_LABEL[l.type],
      });
    }

    // Tlo: zielone gdy autor mowi "kup", czerwone gdy "sprzedaj" (od dnia sygnalu do zmiany zdania)
    // Okresy stanowiska (indeksy swiec) -> pola HTML pod wykresem, przeliczane przy przewijaniu/zoomie
    const stance = stanceByDay(signals, candles);
    const segs: { from: number; to: number; up: boolean }[] = [];
    for (let i = 0; i < stance.length; ) {
      let j = i;
      while (j + 1 < stance.length && stance[j + 1] === stance[i]) j++;
      if (stance[i] !== 0) segs.push({ from: i, to: j, up: stance[i] > 0 });
      i = j + 1;
    }
    const layout = () => {
      const ts = chart.timeScale();
      const paneW = ts.width();
      const out: Band[] = [];
      for (const sg of segs) {
        const half = (ts.options().barSpacing ?? 6) / 2;
        const ca = ts.logicalToCoordinate(sg.from as never);
        const cb = ts.logicalToCoordinate(sg.to as never);
        if (ca == null || cb == null) continue;
        const a = ca - half;
        const b = cb + half;
        const left = Math.max(0, a);
        const right = Math.min(paneW, b);
        if (right > left) out.push({ left, width: right - left, up: sg.up });
      }
      setBands(out);
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(layout);
    chart.timeScale().subscribeSizeChange(layout);

    if (onSelect) {
      chart.subscribeClick((p) => {
        if (!p.time) return;
        const hit = signals.find((s) => s.entryDate === p.time);
        if (hit) onSelect(hit);
      });
    }

    // Zakres: od ~30 dni przed pierwszym sygnalem do konca
    const first = signals.map((s) => s.entryDate).filter(Boolean).sort()[0];
    if (first) {
      const from = new Date(first);
      from.setDate(from.getDate() - 30);
      const fromStr = from.toISOString().slice(0, 10);
      chart.timeScale().setVisibleRange({ from: fromStr as Time, to: candles[candles.length - 1].time as Time });
    } else {
      chart.timeScale().fitContent();
    }

    // pierwsze rozlozenie po tym, jak wykres zna juz swoj rozmiar
    const raf = requestAnimationFrame(() => requestAnimationFrame(layout));

    return () => {
      cancelAnimationFrame(raf);
      chart.remove();
      chartRef.current = null;
    };
  }, [candles, signals, selectedVideo, onSelect, levels]);

  return (
    <div className="chart-wrap">
      <div className="chart-bands" aria-hidden="true">
        {bands.map((b, i) => (
          <div key={i} className={b.up ? "cband up" : "cband down"} style={{ left: b.left, width: b.width }} />
        ))}
      </div>
      <div ref={ref} className="chart" />
    </div>
  );
}
