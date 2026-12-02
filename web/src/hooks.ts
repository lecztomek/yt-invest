import { useEffect, useState } from "react";
import { loadPrices, stanceByDay, type Candle, type Meta, type Signal } from "./data";

/** Ceny wszystkich instrumentow (cache w loadPrices). */
export function useAllPrices(meta: Meta) {
  const [prices, setPrices] = useState<Record<string, Candle[]>>({});
  useEffect(() => {
    Promise.all(meta.instruments.map((i) => loadPrices(i.slug).then((c) => [i.key, c] as const))).then((all) =>
      setPrices(Object.fromEntries(all)),
    );
  }, [meta]);
  return prices;
}

export function sparkPoints(candles: Candle[] | undefined, n = 60, w = 200, h = 40): string {
  if (!candles?.length) return "";
  const v = candles.slice(-n).map((c) => c.close);
  const lo = Math.min(...v);
  const hi = Math.max(...v);
  return v.map((x, i) => `${((i * w) / (v.length - 1)).toFixed(1)},${(h - 2 - ((x - lo) / (hi - lo || 1)) * (h - 4)).toFixed(1)}`).join(" ");
}

/** Pasy stanowiska autora do miniatury wykresu: odcinki "kup" (zielone) i "sprzedaj" (czerwone). */
export function sparkBands(candles: Candle[] | undefined, signals: Signal[], n = 60, w = 200) {
  if (!candles?.length) return [];
  const stance = stanceByDay(signals, candles).slice(-n);
  const len = stance.length;
  const step = w / Math.max(1, len - 1);
  const out: { x: number; width: number; up: boolean }[] = [];
  let start = 0;
  for (let i = 1; i <= len; i++) {
    if (i === len || stance[i] !== stance[start]) {
      if (stance[start] !== 0) out.push({ x: Math.max(0, (start - 0.5) * step), width: (i - start) * step, up: stance[start] > 0 });
      start = i;
    }
  }
  return out;
}
