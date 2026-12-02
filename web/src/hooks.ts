import { useEffect, useState } from "react";
import { loadPrices, type Candle, type Meta } from "./data";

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
