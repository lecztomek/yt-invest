import { useCallback, useEffect, useMemo, useState } from "react";
import { StrategySelect, useData } from "../App";
import { PriceChart } from "../components/PriceChart";
import { EquityChart } from "../components/EquityChart";
import { simulate } from "../strategy";
import { HitBar, OutcomeCell, RecBadge, SignalExtras, Stat } from "../components/ui";
import { directionalStats, fmtDate, fmtPct, fmtPrice, fmtRate, loadPrices, REC_LABEL, REC_ORDER, type Candle, type Signal } from "../data";

export function InstrumentPage({ slug }: { slug: string }) {
  const { meta, signals: all, horizon, strategy } = useData();
  const inst = meta.instruments.find((i) => i.slug === slug);
  const [candles, setCandles] = useState<Candle[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    setCandles(null);
    if (inst) loadPrices(inst.slug).then(setCandles);
  }, [inst]);

  const signals = useMemo(
    () => all.filter((s) => s.instrument === inst?.key).sort((a, b) => b.publishedAt.localeCompare(a.publishedAt)),
    [all, inst],
  );
  const onSelect = useCallback((s: Signal) => {
    setSelected(s.videoId);
    document.getElementById(`sig-${s.videoId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, []);

  const strat = useMemo(() => (candles ? simulate(signals, candles, strategy) : null), [signals, candles, strategy]);

  if (!inst) return <p>Nie znaleziono instrumentu.</p>;

  const stats = directionalStats(signals, horizon);
  const buys = signals.filter((s) => s.score > 0);
  const sells = signals.filter((s) => s.score < 0);
  const last = signals[0];

  return (
    <>
      <div className="crumbs"><a href="#/">Przegląd</a> / {inst.group}</div>
      <div className="title-row">
        <h1>{inst.name}</h1>
        <span className="muted">{inst.ticker}</span>
        <span className="title-price">{fmtPrice(inst.lastClose)}</span>
      </div>

      <section className="stats-row">
        <Stat label="Aktualna rekomendacja" value={last ? REC_LABEL[last.rec] : "–"} sub={last ? fmtDate(last.publishedAt) : undefined} />
        <Stat label="Wynik strategii" value={fmtPct(strat?.totalRet)} sub={strategy.label} />
        <Stat label="Kup i trzymaj" value={fmtPct(strat?.holdRet)} sub="ten sam okres" />
        <Stat
          label="Transakcje"
          value={strat ? String(strat.trades.length) : "–"}
          sub={strat ? `zyskowne ${fmtRate(strat.winRate)} z ${strat.closed} zamkniętych · ${strat.position ? `teraz ${strat.position === "long" ? "LONG" : "SHORT"}` : "teraz bez pozycji"}` : undefined}
        />
      </section>

      <div className="card chart-card">
        {candles ? (
          <PriceChart
            candles={candles}
            signals={signals}
            selectedVideo={selected}
            onSelect={onSelect}
            levels={(signals.find((s) => s.videoId === selected) ?? signals.find((s) => s.levels?.length))?.levels}
          />
        ) : (
          <div className="chart muted center">Ładowanie wykresu…</div>
        )}
        <div className="legend">
          {REC_ORDER.map((r) => (
            <span key={r}><span className={`dot dot-${r}`} /> {REC_LABEL[r]}</span>
          ))}
          <span className="muted">· strzałki = sygnały z filmów, słupki na dole = sentyment</span>
        </div>
      </div>

      <div className="card-head" style={{ marginTop: 32 }}>
        <h2 style={{ margin: 0 }}>Strategia</h2>
        <StrategySelect />
      </div>
      <p className="muted small">
        Wejście po zamknięciu sesji w dniu filmu z sygnałem, pozycja trzymana do sygnału wyjścia. Zmień reguły w menu „Strategia”.
        {strat?.exposure != null && ` W pozycji ${fmtRate(strat.exposure)} czasu.`}
      </p>
      {strat && strat.trades.length > 0 ? (
        <>
          <div className="card chart-card">
            <EquityChart result={strat} />
            <div className="legend">
              <span><span className="line line-eq" /> Strategia</span>
              <span><span className="line line-hold" /> Kup i trzymaj</span>
              <span className="muted">· start = 100</span>
            </div>
          </div>
          <div className="table-wrap" style={{ marginTop: 12 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Pozycja</th>
                  <th>Wejście</th>
                  <th>Wyjście</th>
                  <th className="num">Dni</th>
                  <th className="num">Wynik</th>
                </tr>
              </thead>
              <tbody>
                {[...strat.trades].reverse().map((t) => (
                  <tr key={t.entryDate + t.side}>
                    <td><span className={`badge ${t.side === "long" ? "badge-strong_buy" : "badge-strong_sell"}`}>{t.side === "long" ? "LONG" : "SHORT"}</span></td>
                    <td>
                      <a href={`#/v/${t.entryVideo}`}>{fmtDate(t.entryDate)}</a> <span className="muted">@ {fmtPrice(t.entryPrice)}</span>
                    </td>
                    <td>
                      {t.exitDate ? (
                        <><a href={`#/v/${t.exitVideo}`}>{fmtDate(t.exitDate)}</a> <span className="muted">@ {fmtPrice(t.exitPrice)}</span></>
                      ) : (
                        <span className="muted">otwarta · teraz {fmtPrice(t.exitPrice)}</span>
                      )}
                    </td>
                    <td className="num">{t.days}</td>
                    <td className={`num ${t.ret >= 0 ? "pos" : "neg"}`}>{fmtPct(t.ret)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <div className="card empty">Brak sygnałów otwierających pozycję dla tej strategii. Spróbuj łagodniejszej reguły, np. „Każde kup → każde sprzedaj”.</div>
      )}

      <h2>Historia rekomendacji</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Data</th>
              <th>Rekomendacja</th>
              <th className="hide-sm">Uzasadnienie</th>
              <th className="num">Kurs wejścia</th>
              {meta.horizons.map((h) => (
                <th key={h} className={`num ${h === horizon ? "hl" : ""}`}>+{h}d</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {signals.map((s) => (
              <tr
                key={s.videoId}
                id={`sig-${s.videoId}`}
                className={`clickable ${selected === s.videoId ? "selected" : ""}`}
                onClick={() => setSelected(s.videoId === selected ? null : s.videoId)}
              >
                <td>
                  <a href={`#/v/${s.videoId}`} onClick={(e) => e.stopPropagation()}>{fmtDate(s.publishedAt)}</a>
                </td>
                <td><RecBadge rec={s.rec} /></td>
                <td className="hide-sm reason">{s.reason}<SignalExtras s={s} /></td>
                <td className="num">{fmtPrice(s.entryPrice)}</td>
                {meta.horizons.map((h) => (
                  <OutcomeCell key={h} o={s.outcomes[String(h)]} />
                ))}
              </tr>
            ))}
            {signals.length === 0 && (
              <tr><td colSpan={4 + meta.horizons.length} className="muted center">Brak sygnałów w tym wariancie analizy.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <h2>Krótkoterminowo: zmiana kursu po sygnale</h2>
      <p className="muted small">
        Pomocniczo – trafność kierunku po {horizon} sesjach: {fmtRate(stats.rate)} ({stats.hits}/{stats.n}),
        kup {fmtRate(directionalStats(buys, horizon).rate)}, sprzedaj {fmtRate(directionalStats(sells, horizon).rate)}.
      </p>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Rekomendacja</th>
              <th className="num">Liczba</th>
              {meta.horizons.map((h) => <th key={h}>Trafność +{h}d</th>)}
            </tr>
          </thead>
          <tbody>
            {REC_ORDER.map((r) => {
              const rs = signals.filter((s) => s.rec === r);
              if (!rs.length) return null;
              return (
                <tr key={r}>
                  <td><RecBadge rec={r} /></td>
                  <td className="num">{rs.length}</td>
                  {meta.horizons.map((h) => {
                    const v = rs.map((s) => s.outcomes[String(h)]?.hit).filter((x) => x != null) as boolean[];
                    return <td key={h}><HitBar rate={v.length ? v.filter(Boolean).length / v.length : null} /></td>;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted small">
        Wejście = zamknięcie sesji w dniu publikacji filmu. „Neutralnie” liczone jako trafione, gdy |zmiana| &lt; {meta.passBand * 100}%.
      </p>
    </>
  );
}
