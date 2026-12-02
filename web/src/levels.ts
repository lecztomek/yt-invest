import type { Candle, Level, Signal } from "./data";

export type LevelOutcome = "hit" | "broken" | "held" | "untouched" | "suspicious";

export interface LevelStatus {
  outcome: LevelOutcome;
  label: string;
  date?: string;
}

/** Poziom dalej niz 20% od kursu w dniu filmu (krypto: 35%) = najpewniej zle odczytana liczba
 *  (np. "734" zamiast "7340" albo "20" z "20-dniowej sredniej"). */
export function isSuspicious(level: Level, entry: number, instrument?: string) {
  const limit = instrument === "btc" || instrument === "eth" ? 0.35 : 0.2;
  return Math.abs(level.price / entry - 1) > limit;
}

/** Co stalo sie z poziomem podanym w filmie: liczone od sesji publikacji do dzis. */
export function levelStatus(level: Level, s: Signal, candles: Candle[]): LevelStatus | null {
  if (!s.entryDate || !s.entryPrice) return null;
  if (isSuspicious(level, s.entryPrice, s.instrument)) return { outcome: "suspicious", label: "⚠ podejrzana liczba – pomijamy" };
  const after = candles.filter((c) => c.time > s.entryDate!);
  if (!after.length) return { outcome: "untouched", label: "za wcześnie" };
  const L = level.price;
  const above = L > s.entryPrice; // poziom powyzej kursu z dnia filmu
  const hi = (c: Candle) => c.high ?? c.close;
  const lo = (c: Candle) => c.low ?? c.close;
  const touch = after.find((c) => (above ? hi(c) >= L : lo(c) <= L));
  const brk = after.find((c) => (above ? c.close > L : c.close < L));

  switch (level.type) {
    case "target":
      return touch ? { outcome: "hit", label: "✓ osiągnięty", date: touch.time } : { outcome: "untouched", label: "jeszcze nie" };
    case "entry":
      return touch ? { outcome: "hit", label: "kurs tam dotarł", date: touch.time } : { outcome: "untouched", label: "kurs nie dotarł" };
    case "stop":
      return touch ? { outcome: "broken", label: "✗ wybity", date: touch.time } : { outcome: "held", label: "nie wybity" };
    case "resistance":
    case "support": {
      const word = level.type === "resistance" ? "opór" : "wsparcie";
      if (brk) return { outcome: "broken", label: above ? "↑ przebity w górę" : "↓ przebity w dół", date: brk.time };
      if (touch) return { outcome: "held", label: `${word} zadziałał(o)`, date: touch.time };
      return { outcome: "untouched", label: "nietknięty" };
    }
  }
}
