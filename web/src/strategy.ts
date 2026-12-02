import type { Candle, Signal } from "./data";

/**
 * Ocena sygnalow jak strategii pozycyjnej: wejscie na sygnale kupna, trzymanie pozycji
 * az do sygnalu sprzedazy (a nie "czy po N dniach bylo wyzej").
 */
export interface StrategyRules {
  id: string;
  label: string;
  entry: 1 | 2; // minimalna sila sygnalu kupna otwierajacego long (2 = tylko mocne kup)
  exit: 1 | 2; // minimalna sila sygnalu sprzedazy zamykajacego long (2 = tylko mocne sprzedaj)
  short: boolean; // czy sygnal sprzedazy otwiera tez pozycje krotka (zamykana sygnalem kupna)
}

export const STRATEGIES: StrategyRules[] = [
  { id: "any", label: "Każde kup → każde sprzedaj", entry: 1, exit: 1, short: false },
  { id: "strong", label: "Mocne kup → mocne sprzedaj", entry: 2, exit: 2, short: false },
  { id: "strong-any", label: "Mocne kup → każde sprzedaj", entry: 2, exit: 1, short: false },
  { id: "any-ls", label: "Long/short na każdym sygnale", entry: 1, exit: 1, short: true },
  { id: "strong-ls", label: "Long/short na mocnych", entry: 2, exit: 2, short: true },
];

export interface Trade {
  side: "long" | "short";
  entryDate: string;
  entryPrice: number;
  entryVideo: string;
  exitDate: string | null; // null = pozycja otwarta
  exitPrice: number; // dla otwartej: ostatni kurs
  exitVideo: string | null;
  ret: number;
  days: number;
}

export interface StrategyResult {
  trades: Trade[];
  totalRet: number | null; // skumulowany wynik strategii od pierwszego sygnalu
  holdRet: number | null; // kup i trzymaj w tym samym okresie
  winRate: number | null; // % zamknietych transakcji na plusie
  closed: number;
  position: "long" | "short" | null;
  equity: { time: string; value: number }[]; // strategia, start = 100
  hold: { time: string; value: number }[]; // kup i trzymaj, start = 100
  exposure: number | null; // % dni w pozycji
}

const DAY = 86400000;

export function simulate(signals: Signal[], candles: Candle[], rules: StrategyRules): StrategyResult {
  const empty: StrategyResult = {
    trades: [], totalRet: null, holdRet: null, winRate: null, closed: 0, position: null, equity: [], hold: [], exposure: null,
  };
  // opisy rynku i warunki nie otwieraja ani nie zamykaja pozycji
  const sigs = signals.filter((s) => s.entryDate && s.evaluable !== false).sort((a, b) =>
    a.entryDate === b.entryDate ? a.publishedAt.localeCompare(b.publishedAt) : a.entryDate!.localeCompare(b.entryDate!),
  );
  if (!sigs.length || !candles.length) return empty;

  // ostatni sygnal danego dnia wygrywa
  const byDay = new Map<string, Signal>();
  for (const s of sigs) byDay.set(s.entryDate!, s);

  const startIdx = candles.findIndex((c) => c.time >= sigs[0].entryDate!);
  if (startIdx < 0) return empty;

  const trades: Trade[] = [];
  let pos: { side: "long" | "short"; idx: number; video: string } | null = null;
  let eq = 100;
  let inPos = 0;
  const equity: StrategyResult["equity"] = [];
  const hold: StrategyResult["hold"] = [];
  const base = candles[startIdx].close;

  const close = (i: number, video: string | null) => {
    if (!pos) return;
    const e = candles[pos.idx].close;
    const x = candles[i].close;
    trades.push({
      side: pos.side, entryDate: candles[pos.idx].time, entryPrice: e, entryVideo: pos.video,
      exitDate: video === null && i === candles.length - 1 ? null : candles[i].time, exitPrice: x, exitVideo: video,
      ret: pos.side === "long" ? x / e - 1 : e / x - 1,
      days: Math.round((Date.parse(candles[i].time) - Date.parse(candles[pos.idx].time)) / DAY),
    });
    pos = null;
  };

  for (let i = startIdx; i < candles.length; i++) {
    const c = candles[i];
    // wynik dnia dla pozycji otwartej wczesniej (wejscie/wyjscie po zamknieciu sesji)
    if (pos && i > pos.idx) {
      const r = c.close / candles[i - 1].close - 1;
      eq *= 1 + (pos.side === "long" ? r : -r);
      inPos++;
    }
    const s = byDay.get(c.time);
    if (s) {
      const buy = s.score >= rules.entry;
      const longExit = s.score < 0 && -s.score >= rules.exit;
      const shortExit = s.score > 0 && s.score >= rules.exit; // kupno zamyka shorta wg progu wyjscia
      if (pos?.side === "long" && longExit) close(i, s.videoId);
      else if (pos?.side === "short" && shortExit) close(i, s.videoId);
      if (!pos) {
        if (buy) pos = { side: "long", idx: i, video: s.videoId };
        else if (rules.short && s.score <= -rules.entry) pos = { side: "short", idx: i, video: s.videoId };
      }
    }
    equity.push({ time: c.time, value: eq });
    hold.push({ time: c.time, value: (c.close / base) * 100 });
  }
  const position = pos ? (pos as { side: "long" | "short" }).side : null;
  if (pos) close(candles.length - 1, null);

  const closedTrades = trades.filter((t) => t.exitDate);
  const days = candles.length - 1 - startIdx;
  return {
    trades,
    totalRet: eq / 100 - 1,
    holdRet: candles[candles.length - 1].close / base - 1,
    winRate: closedTrades.length ? closedTrades.filter((t) => t.ret > 0).length / closedTrades.length : null,
    closed: closedTrades.length,
    position,
    equity,
    hold,
    exposure: days > 0 ? inPos / days : null,
  };
}
