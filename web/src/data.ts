export type Rec = "strong_buy" | "weak_buy" | "pass" | "weak_sell" | "strong_sell";

export interface Outcome {
  ret: number | null;
  hit: boolean | null;
}

export interface Signal {
  instrument: string;
  videoId: string;
  provider: string;
  model: string;
  promptVersion: string;
  runId: string;
  rec: Rec;
  score: number;
  reason: string;
  channel: string;
  publishedAt: string;
  entryDate: string | null;
  entryPrice: number | null;
  outcomes: Record<string, Outcome>;
  shortTerm?: "up" | "down" | "sideways" | null;
  levels?: Level[];
  statementType?: "forecast" | "action" | "conditional" | "description" | null;
  evaluable?: boolean; // false = opis rynku albo warunek - nie liczymy jako sygnalu
}

export const STATEMENT_LABEL = {
  forecast: "prognoza",
  action: "działanie",
  conditional: "warunek",
  description: "opis rynku",
} as const;

/** Sygnal kierunkowy do oceny: kup/sprzedaj bedace prognoza lub dzialaniem (nie opisem). */
export const isCall = (s: Signal) => s.score !== 0 && s.evaluable !== false;

/** Tylko zmiany stanowiska: pierwszy sygnal z serii tych samych (np. 12x "kup" pod rzad = 1 decyzja). */
export function stanceChanges(signals: Signal[]): Signal[] {
  const by = new Map<string, Signal[]>();
  for (const s of signals.filter(isCall)) {
    if (!by.has(s.instrument)) by.set(s.instrument, []);
    by.get(s.instrument)!.push(s);
  }
  const out: Signal[] = [];
  for (const arr of by.values()) {
    arr.sort((a, b) => a.publishedAt.localeCompare(b.publishedAt));
    let prev = 0;
    for (const s of arr) {
      const sg = Math.sign(s.score);
      if (sg !== prev) out.push(s);
      prev = sg;
    }
  }
  return out;
}

/** Stanowisko autora na kazda sesje: +1 od sygnalu "kup" do zmiany zdania, -1 dla "sprzedaj", 0 gdy brak.
 *  Stanowisko wygasa, jesli autor go nie potwierdzil przez `expireDays` dni (np. przerwa w danych). */
export function stanceByDay(signals: Signal[], candles: { time: string }[], expireDays = 21): number[] {
  const calls = signals.filter((s) => isCall(s) && s.entryDate).sort((a, b) => a.entryDate!.localeCompare(b.entryDate!));
  const out: number[] = [];
  let i = 0;
  let cur = 0;
  let lastConfirm = "";
  for (const c of candles) {
    while (i < calls.length && calls[i].entryDate! <= c.time) {
      cur = Math.sign(calls[i].score);
      lastConfirm = calls[i].entryDate!;
      i++;
    }
    const age = lastConfirm ? (Date.parse(c.time) - Date.parse(lastConfirm)) / 86400000 : Infinity;
    out.push(age <= expireDays ? cur : 0);
  }
  return out;
}

/** Trafnosc oczekiwan krotkoterminowych ("w tym tygodniu w gore/dol") po N sesjach. */
export function shortTermStats(signals: Signal[], horizon = 5): HitStats {
  let n = 0, hits = 0, sum = 0;
  for (const s of signals) {
    if (s.shortTerm !== "up" && s.shortTerm !== "down") continue;
    const r = s.outcomes[String(horizon)]?.ret;
    if (r == null) continue;
    n++;
    const dir = s.shortTerm === "up" ? 1 : -1;
    if (r * dir > 0) hits++;
    sum += r * dir;
  }
  return { n, hits, rate: n ? hits / n : null, avgRet: n ? sum / n : null };
}

export interface Level {
  type: "target" | "support" | "resistance" | "stop" | "entry";
  price: number;
  corrected?: boolean; // poprawiona ucieta cyfra (np. 760 -> 7600)
}

export const LEVEL_LABEL: Record<Level["type"], string> = {
  target: "cel",
  support: "wsparcie",
  resistance: "opór",
  stop: "stop",
  entry: "wejście",
};

export const SHORT_LABEL = { up: "↑ krótko w górę", down: "↓ krótko w dół", sideways: "→ krótko bokiem" } as const;

export interface Instrument {
  key: string;
  slug: string;
  name: string;
  ticker: string;
  group: string;
  signalCount: number;
  lastClose: number | null;
  lastDate: string | null;
}

export interface Run {
  id: string;
  provider: string;
  model: string;
  promptVersion: string;
  videos: number;
}

export interface Video {
  id: string;
  channel: string;
  publishedAt: string;
  url: string;
  lang: string | null;
  title: string | null;
}

export interface Meta {
  generatedAt: string;
  defaultRunId: string;
  horizons: number[];
  passBand: number;
  runs: Run[];
  instruments: Instrument[];
  videos: Video[];
}

export interface Candle {
  time: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number;
}

export async function loadAll(): Promise<{ meta: Meta; signals: Signal[] }> {
  const [meta, signals] = await Promise.all([
    fetch("data/meta.json").then((r) => r.json()),
    fetch("data/signals.json").then((r) => r.json()),
  ]);
  return { meta, signals };
}

const priceCache = new Map<string, Promise<Candle[]>>();
export function loadPrices(slug: string): Promise<Candle[]> {
  if (!priceCache.has(slug)) {
    priceCache.set(
      slug,
      fetch(`data/prices/${slug}.json`).then((r) => r.json()),
    );
  }
  return priceCache.get(slug)!;
}

export const REC_LABEL: Record<Rec, string> = {
  strong_buy: "Mocne kup",
  weak_buy: "Słabe kup",
  pass: "Neutralnie",
  weak_sell: "Słabe sprzedaj",
  strong_sell: "Mocne sprzedaj",
};

export const REC_ORDER: Rec[] = ["strong_buy", "weak_buy", "pass", "weak_sell", "strong_sell"];

export interface HitStats {
  n: number;
  hits: number;
  rate: number | null;
  avgRet: number | null; // sredni zwrot "w kierunku sygnalu" (sell => -ret)
}

/** Skutecznosc kierunkowa: tylko sygnaly kup/sprzedaj (bez "pass"). */
export function directionalStats(signals: Signal[], horizon: number): HitStats {
  let n = 0;
  let hits = 0;
  let sum = 0;
  for (const s of signals) {
    if (!isCall(s)) continue;
    const o = s.outcomes[String(horizon)];
    if (!o || o.ret == null || o.hit == null) continue;
    n++;
    if (o.hit) hits++;
    sum += Math.sign(s.score) * o.ret;
  }
  return { n, hits, rate: n ? hits / n : null, avgRet: n ? sum / n : null };
}

/** Polska odmiana: 1 sygnal, 2-4 sygnaly, 5+ sygnalow. */
export function plural(n: number, one: string, few: string, many: string) {
  if (n === 1) return `${n} ${one}`;
  const d = n % 10, t = n % 100;
  return `${n} ${d >= 2 && d <= 4 && (t < 12 || t > 14) ? few : many}`;
}

/** Zmiana kursu od sygnalu; null gdy od filmu nie minela jeszcze zadna sesja. */
export function moveSince(entryDate: string | null, entryPrice: number | null, candles?: { time: string; close: number }[]) {
  if (!entryDate || !entryPrice || !candles?.length) return null;
  const last = candles[candles.length - 1];
  if (last.time <= entryDate) return null;
  return last.close / entryPrice - 1;
}

export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return "–";
  return `${v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
}

export function fmtRate(v: number | null | undefined): string {
  if (v == null) return "–";
  return `${Math.round(v * 100)}%`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleDateString("pl-PL", { day: "2-digit", month: "short", year: "numeric" });
}

export function fmtPrice(v: number | null | undefined): string {
  if (v == null) return "–";
  const digits = Math.abs(v) < 10 ? 4 : Math.abs(v) < 1000 ? 2 : 0;
  return v.toLocaleString("pl-PL", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
