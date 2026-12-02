import { useEffect, useRef } from "react";
import {
  createChart,
  ColorType,
  type IChartApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { Candle, Level, Signal } from "../data";
import { LEVEL_LABEL, REC_LABEL } from "../data";

const COLORS: Record<string, string> = {
  strong_buy: "#15803d",
  weak_buy: "#4ade80",
  pass: "#94a3b8",
  weak_sell: "#f87171",
  strong_sell: "#b91c1c",
};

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

/** Wykres swiecowy z naniesionymi sygnalami + pod spodem histogram "sentymentu" (score). */
export function PriceChart({ candles, signals, selectedVideo, onSelect, levels }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const text = cssVar("--text-muted") || "#64748b";
    const grid = cssVar("--grid") || "#e2e8f0";

    const chart = createChart(ref.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: text, fontFamily: "inherit" },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.28 } },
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

    // Sygnaly -> markery (jeden dzien moze miec kilka filmow; markery musza byc posortowane)
    const markers: SeriesMarker<Time>[] = signals
      .filter((s) => s.entryDate)
      .sort((a, b) => a.entryDate!.localeCompare(b.entryDate!))
      .map((s) => {
        const buy = s.score > 0;
        const sell = s.score < 0;
        const selected = selectedVideo === s.videoId;
        return {
          time: s.entryDate as Time,
          position: buy ? "belowBar" : sell ? "aboveBar" : "inBar",
          shape: buy ? "arrowUp" : sell ? "arrowDown" : "circle",
          color: COLORS[s.rec],
          size: Math.abs(s.score) === 2 ? 2 : 1,
          text: selected ? REC_LABEL[s.rec] : undefined,
          id: s.videoId,
        };
      });
    series.setMarkers(markers);
    for (const l of levels ?? []) {
      series.createPriceLine({
        price: l.price, color: LEVEL_COLOR[l.type], lineWidth: 1, lineStyle: 2, axisLabelVisible: true,
        title: LEVEL_LABEL[l.type],
      });
    }

    // Histogram sentymentu pod wykresem
    const hist = chart.addHistogramSeries({
      priceScaleId: "sentiment",
      priceFormat: { type: "custom", formatter: (v: number) => v.toFixed(0) },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("sentiment").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 }, visible: false });
    const byDay = new Map<string, Signal>();
    for (const s of signals) if (s.entryDate) byDay.set(s.entryDate, s);
    hist.setData(
      [...byDay.values()]
        .sort((a, b) => a.entryDate!.localeCompare(b.entryDate!))
        .map((s) => ({ time: s.entryDate as Time, value: s.score === 0 ? 0.25 : s.score, color: COLORS[s.rec] })),
    );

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

    return () => {
      chart.remove();
      chartRef.current = null;
    };
  }, [candles, signals, selectedVideo, onSelect, levels]);

  return <div ref={ref} className="chart" />;
}
