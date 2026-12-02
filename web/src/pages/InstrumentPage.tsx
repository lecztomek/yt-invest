import { useCallback, useEffect, useMemo, useState } from "react";
import { StrategySelect, useData } from "../App";
import { PriceChart } from "../components/PriceChart";
import { EquityChart } from "../components/EquityChart";
import { simulate } from "../strategy";
import { OutcomeCell, RecBadge, SignalExtras } from "../components/ui";
import {
  directionalStats, fmtDate, fmtPct, fmtPrice, isCall, loadPrices, moveSince, shortTermStats, stanceChanges,
  type Candle, type Signal,
} from "../data";

/** Instrument: stanowisko autora jednym zdaniem, wykres, lista sygnalow; strategia i tabele w szczegolach. */
export function InstrumentPage({ slug }: { slug: string }) {
  const { meta, signals: all, strategy } = useData();
  const inst = meta.instruments.find((i) => i.slug === slug);
  const [candles, setCandles] = useState<Candle[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [details, setDetails] = useState(false);

  useEffect(() => {
    setCandles(null);
    if (inst) loadPrices(inst.slug).then(setCandles);
  }, [inst]);

  const signals = useMemo(
    () => all.filter((s) => s.instrument === inst?.key).sort((a, b) => b.publishedAt.localeCompare(a.publishedAt)),
    [all, inst],
  );
  const calls = useMemo(() => signals.filter(isCall), [signals]);
  const onSelect = useCallback((s: Signal) => {
    setSelected(s.videoId);
    document.getElementById(`sig-${s.videoId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, []);
  const strat = useMemo(() => (candles && details ? simulate(signals, candles, strategy) : null), [signals, candles, strategy, details]);

  if (!inst) return <p>Nie znaleziono instrumentu.</p>;

  const last = calls[0];
  const lastMove = last && candles ? moveSince(last.entryDate, last.entryPrice, candles) : null;
  const lastRight = lastMove == null || !last ? null : (lastMove > 0) === (last.score > 0);
  const st = shortTermStats(signals, 5);
  const pos = directionalStats(stanceChanges(signals), 20);
  const pct = (r: number | null) => (r == null ? "–" : `${Math.round(r * 100)}%`);
  const list = showAll ? calls : calls.slice(0, 8);

  return (
    <>
      <div className="crumbs"><a href="#/">Teraz</a> / {inst.group}</div>
      <div className="title-row">
        <h1>{inst.name}</h1>
        <span className="title-price">{fmtPrice(inst.lastClose)}</span>
      </div>

      <p className="lead">
        {last ? (
          <>
            Autor: <span className={`pill ${last.score > 0 ? "pill-up" : "pill-down"}`}>{last.score > 0 ? "▲ kup" : "▼ sprzedaj"}</span> od{" "}
            {fmtDate(last.publishedAt)}
            {lastMove != null && (
              <>
                {" · "}kurs od tamtej pory{" "}
                <b className={lastRight ? "pos" : "neg"}>{fmtPct(lastMove)} {lastRight ? "✓" : "✗"}</b>
              </>
            )}
          </>
        ) : (
          "Autor nie dał jeszcze wyraźnego sygnału kup/sprzedaj dla tego instrumentu."
        )}
        <br />
        <span className="muted small">
          Trafność dla {inst.name}: krótko {pct(st.rate)} ({st.n}), pozycyjnie {pct(pos.rate)} ({pos.n})
        </span>
      </p>

      <div className="card chart-card">
        {candles ? (
          <PriceChart
            candles={candles}
            signals={calls}
            selectedVideo={selected}
            onSelect={onSelect}
            levels={(signals.find((s) => s.videoId === selected) ?? signals.find((s) => s.levels?.length))?.levels}
          />
        ) : (
          <div className="chart muted center">Ładowanie wykresu…</div>
        )}
        <div className="legend">
          <span><span className="sw" style={{ background: "rgba(34,197,94,.35)" }} /> autor mówi „kup”</span>
          <span><span className="sw" style={{ background: "rgba(239,68,68,.35)" }} /> autor mówi „sprzedaj”</span>
          <span className="muted">· od dnia filmu do zmiany zdania · linie przerywane = poziomy z filmu</span>
        </div>
      </div>

      <h2>Sygnały</h2>
      <div className="card">
        {list.map((s) => {
          const m = candles ? moveSince(s.entryDate, s.entryPrice, candles) : null;
          const ok = m == null ? null : (m > 0) === (s.score > 0);
          return (
            <a key={s.videoId} id={`sig-${s.videoId}`} href={`#/v/${s.videoId}`} className={`sig-row ${selected === s.videoId ? "selected" : ""}`}>
              <span className="muted small sig-date">{fmtDate(s.publishedAt)}</span>
              <span className={`pill ${s.score > 0 ? "pill-up" : "pill-down"}`}>{s.score > 0 ? "▲ kup" : "▼ sprzedaj"}</span>
              <span className="sig-reason">{s.reason}</span>
              <span className={`sig-move ${ok == null ? "muted" : ok ? "pos" : "neg"}`}>{m == null ? "–" : `${fmtPct(m)} ${ok ? "✓" : "✗"}`}</span>
            </a>
          );
        })}
        {calls.length === 0 && <div className="empty">Brak sygnałów kup/sprzedaj.</div>}
      </div>
      {calls.length > 8 && (
        <button type="button" className="btn link-btn" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Pokaż mniej" : `Pokaż wszystkie (${calls.length})`}
        </button>
      )}

      <div className="details-toggle">
        <button type="button" className="btn" onClick={() => setDetails(!details)} aria-expanded={details}>
          {details ? "Ukryj szczegóły" : "Szczegóły: strategia i pełna historia"}
        </button>
      </div>

      {details && (
        <>
          <div className="card-head">
            <h2>Strategia: {fmtPct(strat?.totalRet)} <span className="muted small">vs kup i trzymaj {fmtPct(strat?.holdRet)}</span></h2>
            <StrategySelect />
          </div>
          {strat && strat.trades.length > 0 ? (
            <div className="card chart-card">
              <EquityChart result={strat} />
              <div className="legend">
                <span><span className="line line-eq" /> Strategia</span>
                <span><span className="line line-hold" /> Kup i trzymaj</span>
                <span className="muted">· {strat.trades.length} transakcji, teraz {strat.position ? (strat.position === "long" ? "LONG" : "SHORT") : "bez pozycji"}</span>
              </div>
            </div>
          ) : (
            <div className="card empty">Ta strategia nie zawarła tu żadnej transakcji.</div>
          )}

          <h2>Pełna historia (z opisami rynku)</h2>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Data</th>
                  <th>Ocena</th>
                  <th className="hide-sm">Uzasadnienie</th>
                  <th className="num">Kurs</th>
                  {meta.horizons.map((h) => <th key={h} className="num">+{h}d</th>)}
                </tr>
              </thead>
              <tbody>
                {signals.map((s) => (
                  <tr key={s.videoId} className={isCall(s) ? "" : "dim"}>
                    <td><a href={`#/v/${s.videoId}`}>{fmtDate(s.publishedAt)}</a></td>
                    <td><RecBadge rec={s.rec} /></td>
                    <td className="hide-sm reason">{s.reason}<SignalExtras s={s} /></td>
                    <td className="num">{fmtPrice(s.entryPrice)}</td>
                    {meta.horizons.map((h) => <OutcomeCell key={h} o={isCall(s) ? s.outcomes[String(h)] : undefined} />)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
