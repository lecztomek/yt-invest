import { useCallback, useEffect, useMemo, useState } from "react";
import { useData } from "../App";
import { PriceChart } from "../components/PriceChart";
import { HitBar, OutcomeCell, RecBadge, Stat } from "../components/ui";
import { directionalStats, fmtDate, fmtPct, fmtPrice, fmtRate, loadPrices, REC_LABEL, REC_ORDER, type Candle, type Signal } from "../data";

export function InstrumentPage({ slug }: { slug: string }) {
  const { meta, signals: all, horizon } = useData();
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

  if (!inst) return <p>Nie znaleziono instrumentu.</p>;

  const stats = directionalStats(signals, horizon);
  const buys = signals.filter((s) => s.score > 0);
  const sells = signals.filter((s) => s.score < 0);
  const last = signals[0];
  const first = candles?.find((c) => last && c.time >= (signals[signals.length - 1]?.entryDate ?? ""));
  const holdRet = candles && first ? (candles[candles.length - 1].close - first.close) / first.close : null;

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
        <Stat label={`Trafność (${horizon} sesji)`} value={fmtRate(stats.rate)} sub={`${stats.hits}/${stats.n} sygnałów kup/sprzedaj`} />
        <Stat label="Śr. wynik sygnału" value={fmtPct(stats.avgRet, 2)} sub={`kup: ${fmtRate(directionalStats(buys, horizon).rate)} · sprzedaj: ${fmtRate(directionalStats(sells, horizon).rate)}`} />
        <Stat label="Kup i trzymaj" value={fmtPct(holdRet)} sub="od pierwszego sygnału" />
      </section>

      <div className="card chart-card">
        {candles ? (
          <PriceChart candles={candles} signals={signals} selectedVideo={selected} onSelect={onSelect} />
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
                <td className="hide-sm reason">{s.reason}</td>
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

      <h2>Skuteczność wg typu rekomendacji</h2>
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
