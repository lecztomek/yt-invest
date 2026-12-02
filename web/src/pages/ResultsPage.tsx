import { useMemo, useState } from "react";
import { HorizonSelect, RunSelect, StrategySelect, useData } from "../App";
import { directionalStats, fmtPct, isCall, REC_LABEL, REC_ORDER, shortTermStats, stanceChanges, type HitStats, type Signal } from "../data";
import { useAllPrices } from "../hooks";
import { levelStatus } from "../levels";
import { simulate } from "../strategy";
import { StatsDetails } from "./StatsPage";

const HORIZON = 20;

/** Wyniki: werdykt jednym zdaniem, 3 liczby, jeden wykres; reszta pod "Pokaz szczegoly". */
export function ResultsPage() {
  const { meta, signals, strategy } = useData();
  const prices = useAllPrices(meta);
  const [details, setDetails] = useState(false);

  const rows = useMemo(
    () =>
      meta.instruments
        .map((inst) => {
          const c = prices[inst.key];
          const s = signals.filter((x) => x.instrument === inst.key);
          return { inst, r: c ? simulate(s, c, strategy) : null };
        })
        .filter((x) => x.r && x.r.trades.length)
        .sort((a, b) => b.r!.totalRet! - b.r!.holdRet! - (a.r!.totalRet! - a.r!.holdRet!)),
    [meta, signals, prices, strategy],
  );

  const changes = stanceChanges(signals);
  const hit = directionalStats(changes, HORIZON);
  const st = shortTermStats(signals, 5);
  const avg = (f: (x: (typeof rows)[number]) => number) => (rows.length ? rows.reduce((a, x) => a + f(x), 0) / rows.length : null);
  const avgStrat = avg((x) => x.r!.totalRet!);
  const avgHold = avg((x) => x.r!.holdRet!);
  const beat = rows.filter((x) => x.r!.totalRet! > x.r!.holdRet!).length;

  const word = (h: HitStats) =>
    h.n < 20 || h.rate == null ? "za mało danych" :
    h.rate < 0.53 ? "jak rzut monetą" : h.rate < 0.6 ? "trochę lepiej niż przypadek" : "wyraźnie lepiej niż przypadek";
  const verdict = `Krótkoterminowo: ${word(st)}. Pozycyjnie: ${word(hit)}.`;
  const verdictSub =
    avgStrat != null && avgHold != null
      ? avgStrat > avgHold
        ? "Granie pod jego sygnały wychodzi lepiej niż samo trzymanie."
        : "Granie pod jego sygnały wychodzi gorzej niż samo trzymanie."
      : "";

  const max = Math.max(10, ...rows.flatMap((x) => [Math.abs(x.r!.totalRet! * 100), Math.abs(x.r!.holdRet! * 100)]));
  const w = (v: number) => `${Math.min(Math.abs(v * 100) / max, 1) * 100}%`;

  return (
    <>
      <section className="hero">
        <div className="hero-label">Czy warto go słuchać? · {meta.videos.length} filmów</div>
        <div className="hero-verdict">{verdict}</div>
        <div className="hero-sub">{verdictSub}</div>
      </section>

      <section className="stats-row">
        <div className="stat">
          <div className="stat-label">Krótko: „w tym tygodniu w górę/dół”</div>
          <div className="stat-value">{st.rate != null ? Math.round(st.rate * 100) + "%" : "–"}</div>
          <div className="stat-sub">{st.hits} z {st.n} trafionych po 5 sesjach · 50% = rzut monetą</div>
        </div>
        <div className="stat">
          <div className="stat-label">Pozycyjnie: zmiany stanowiska</div>
          <div className="stat-value">{hit.rate != null ? Math.round(hit.rate * 100) + "%" : "–"}</div>
          <div className="stat-sub">{hit.hits} z {hit.n} zmian kup↔sprzedaj trafionych po {HORIZON} sesjach</div>
        </div>
        <div className="stat">
          <div className="stat-label">Strategia, średnio na instrument</div>
          <div className={`stat-value ${avgStrat != null && avgHold != null ? (avgStrat >= avgHold ? "pos" : "neg") : ""}`}>{fmtPct(avgStrat)}</div>
          <div className="stat-sub">kup i trzymaj: {fmtPct(avgHold)} · lepiej na {beat} z {rows.length}</div>
        </div>

      </section>

      <div className="card chart-card">
        <div className="card-head">
          <h2>Strategia vs kup i trzymaj</h2>
          <StrategySelect />
        </div>
        <div className="bars">
          {rows.map(({ inst, r }) => (
            <a key={inst.key} href={`#/i/${inst.slug}`} className="bar-row">
              <span className="bar-name">{inst.name}</span>
              <span className="bar-track">
                <span className="bar-half neg-side">
                  {r!.totalRet! < 0 && <span className="bar strat" style={{ width: w(r!.totalRet!) }} />}
                  {r!.holdRet! < 0 && <span className="bar hold" style={{ width: w(r!.holdRet!) }} />}
                </span>
                <span className="bar-half pos-side">
                  {r!.totalRet! > 0 && <span className="bar strat" style={{ width: w(r!.totalRet!) }} />}
                  {r!.holdRet! > 0 && <span className="bar hold" style={{ width: w(r!.holdRet!) }} />}
                </span>
              </span>
              <span className={`bar-val ${r!.totalRet! >= r!.holdRet! ? "pos" : "neg"}`}>{fmtPct(r!.totalRet)}</span>
            </a>
          ))}
        </div>
        <div className="legend">
          <span><span className="sw strat" /> strategia</span>
          <span><span className="sw hold" /> kup i trzymaj</span>
          <span className="muted">· od pierwszego sygnału dla instrumentu · zielona wartość = lepiej niż trzymanie</span>
        </div>
      </div>

      <div className="details-toggle">
        <button type="button" className="btn" onClick={() => setDetails(!details)} aria-expanded={details}>
          {details ? "Ukryj szczegóły" : "Pokaż szczegóły"}
        </button>
      </div>
      {details && <Details signals={signals} prices={prices} />}
    </>
  );
}

function Details({ signals, prices }: { signals: Signal[]; prices: ReturnType<typeof useAllPrices> }) {
  const { meta } = useData();
  const levelStats = useMemo(() => {
    const acc = { target: { hit: 0, total: 0 }, stop: { hit: 0, total: 0 }, sr: { hit: 0, total: 0 } };
    let suspicious = 0;
    for (const s of signals) {
      const c = prices[s.instrument];
      if (!c || !s.levels?.length) continue;
      for (const l of s.levels) {
        const st = levelStatus(l, s, c);
        if (!st || st.label === "za wcześnie") continue;
        if (st.outcome === "suspicious") { suspicious++; continue; }
        if (l.type === "target") { acc.target.total++; if (st.outcome === "hit") acc.target.hit++; }
        if (l.type === "stop") { acc.stop.total++; if (st.outcome === "broken") acc.stop.hit++; }
        if (l.type === "support" || l.type === "resistance") {
          if (st.outcome === "untouched") continue;
          acc.sr.total++; if (st.outcome === "held") acc.sr.hit++;
        }
      }
    }
    return { ...acc, suspicious };
  }, [signals, prices]);

  const calls = useMemo(() => {
    return signals
      .filter((s) => isCall(s) && s.entryPrice)
      .map((s) => {
        const c = prices[s.instrument];
        const now = c?.[c.length - 1]?.close;
        const move = now ? now / s.entryPrice! - 1 : 0;
        return { s, move, signed: Math.sign(s.score) * move };
      })
      .sort((a, b) => Math.abs(b.signed) - Math.abs(a.signed))
      .slice(0, 8);
  }, [signals, prices]);
  const name = (k: string) => meta.instruments.find((i) => i.key === k)?.name ?? k;

  return (
    <>
      <div className="two-col">
        <div className="card pad">
          <h2>Trafność wg siły sygnału (zmiany stanowiska, 20 sesji)</h2>
          {REC_ORDER.filter((r) => r !== "pass").map((r) => {
            const st = directionalStats(stanceChanges(signals).filter((s) => s.rec === r), HORIZON);
            return (
              <div key={r} className="kv">
                <span>{REC_LABEL[r]}</span>
                <span className="kv-bar"><span style={{ width: `${(st.rate ?? 0) * 100}%` }} /></span>
                <span className="num"><b>{st.rate != null ? Math.round(st.rate * 100) + "%" : "–"}</b> <span className="muted">{st.hits}/{st.n}</span></span>
              </div>
            );
          })}
        </div>
        <div className="card pad">
          <h2>Poziomy cenowe z filmów</h2>
          <div className="kv"><span>Cele osiągnięte</span><span /><span className="num"><b>{levelStats.target.hit}</b> / {levelStats.target.total}</span></div>
          <div className="kv"><span>Wsparcia/opory, które zadziałały</span><span /><span className="num"><b>{levelStats.sr.hit}</b> / {levelStats.sr.total}</span></div>
          <div className="kv"><span>Stopy wybite</span><span /><span className="num"><b>{levelStats.stop.hit}</b> / {levelStats.stop.total}</span></div>
          <div className="muted small">Pominięte jako podejrzane (źle odczytana liczba): {levelStats.suspicious}. Poziomy zbierane od promptu v10.</div>
        </div>
      </div>

      <div className="card pad" style={{ marginTop: 16 }}>
        <h2>Największe trafienia i pudła</h2>
        {calls.map(({ s, move, signed }) => (
          <a key={s.videoId + s.instrument} href={`#/v/${s.videoId}`} className="call-row">
            <span className={signed >= 0 ? "pos strong" : "neg strong"}>{signed >= 0 ? "✓" : "✗"}</span>
            <span><b>{name(s.instrument)}</b> · {REC_LABEL[s.rec].toLowerCase()} <span className="muted">{new Date(s.publishedAt).toLocaleDateString("pl-PL", { day: "numeric", month: "short" })}</span></span>
            <span className="num strong">{fmtPct(move)}</span>
          </a>
        ))}
      </div>

      <div className="controls-row">
        <RunSelect />
        <HorizonSelect />
      </div>
      <StatsDetails />
    </>
  );
}
