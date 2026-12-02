import { useEffect, useState } from "react";
import { useData } from "../App";
import { STRATEGIES, simulate } from "../strategy";
import { loadPrices, type Candle } from "../data";
import { HitBar } from "../components/ui";
import { directionalStats, fmtPct, REC_LABEL, REC_ORDER } from "../data";

/** Szczegolowe tabele - pokazywane na stronie Wyniki po kliknieciu "Pokaz szczegoly". */
export function StatsDetails() {
  const { meta, signals, allSignals } = useData();
  const [prices, setPrices] = useState<Record<string, Candle[]>>({});
  useEffect(() => {
    Promise.all(meta.instruments.map((i) => loadPrices(i.slug).then((c) => [i.key, c] as const))).then((all) =>
      setPrices(Object.fromEntries(all)),
    );
  }, [meta]);

  const totals = STRATEGIES.map(() => ({ sum: 0, n: 0 }));
  let holdSum = 0;
  let holdN = 0;
  const rows = meta.instruments.map((inst) => {
    const s = signals.filter((x) => x.instrument === inst.key);
    const c = prices[inst.key];
    const res = STRATEGIES.map((st) => (c ? simulate(s, c, st) : null));
    res.forEach((r, i) => {
      if (r && r.trades.length && r.totalRet != null) {
        totals[i].sum += r.totalRet;
        totals[i].n++;
      }
    });
    const hold = res.find((r) => r?.holdRet != null)?.holdRet ?? null;
    if (hold != null) {
      holdSum += hold;
      holdN++;
    }
    return { inst, res, hold };
  });

  return (
    <>

      <h2>Strategie pozycyjne</h2>
      <p className="muted">
        Wejście na sygnale kupna, trzymanie pozycji do sygnału sprzedaży. Wynik skumulowany od pierwszego sygnału
        dla instrumentu, obok „kup i trzymaj” w tym samym okresie.
      </p>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Instrument</th>
              {STRATEGIES.map((s) => <th key={s.id} className="num">{s.label}</th>)}
              <th className="num">Kup i trzymaj</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ inst, res, hold }) => (
              <tr key={inst.key}>
                <td><a href={`#/i/${inst.slug}`} className="strong">{inst.name}</a></td>
                {res.map((r, i) => (
                  <td key={i} className={`num ${!r || !r.trades.length ? "muted" : r.totalRet! >= (hold ?? 0) ? "pos" : "neg"}`}>
                    {r && r.trades.length ? fmtPct(r.totalRet) : "–"}
                    {r && r.trades.length > 0 && <div className="muted small">{r.trades.length} trans.</div>}
                  </td>
                ))}
                <td className="num muted">{fmtPct(hold)}</td>
              </tr>
            ))}
            <tr className="total">
              <td className="strong">Średnio</td>
              {totals.map((t, i) => <td key={i} className="num strong">{t.n ? fmtPct(t.sum / t.n) : "–"}</td>)}
              <td className="num strong">{holdN ? fmtPct(holdSum / holdN) : "–"}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="muted small">Zielony = strategia lepsza niż kup i trzymaj, czerwony = gorsza. Średnia tylko z instrumentów, na których strategia zawarła transakcję.</p>

      <h2>Krótkoterminowo: kierunek po N sesjach</h2>
      <p className="muted">
        Pomocniczo. Trafność kierunkowa: sygnał „kup” trafiony, gdy kurs wzrósł po N sesjach; „sprzedaj” – gdy spadł. Neutralne
        pominięte. Śr. wynik = średni zwrot w kierunku rekomendacji.
      </p>

      <h2>Wg instrumentu</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Instrument</th>
              {meta.horizons.map((h) => <th key={h}>+{h}d</th>)}
              {meta.horizons.map((h) => <th key={`r${h}`} className="num hide-sm">Śr. +{h}d</th>)}
            </tr>
          </thead>
          <tbody>
            {meta.instruments.map((inst) => {
              const s = signals.filter((x) => x.instrument === inst.key);
              const st = meta.horizons.map((h) => directionalStats(s, h));
              return (
                <tr key={inst.key}>
                  <td><a href={`#/i/${inst.slug}`} className="strong">{inst.name}</a> <span className="muted small">({st[0].n})</span></td>
                  {st.map((x, i) => <td key={i}><HitBar rate={x.rate} /></td>)}
                  {st.map((x, i) => (
                    <td key={`r${i}`} className={`num hide-sm ${x.avgRet == null ? "" : x.avgRet >= 0 ? "pos" : "neg"}`}>{fmtPct(x.avgRet, 2)}</td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <h2>Wg siły rekomendacji</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Rekomendacja</th>
              <th className="num">Liczba</th>
              {meta.horizons.map((h) => <th key={h}>+{h}d</th>)}
            </tr>
          </thead>
          <tbody>
            {REC_ORDER.map((r) => {
              const s = signals.filter((x) => x.rec === r);
              return (
                <tr key={r}>
                  <td>{REC_LABEL[r]}</td>
                  <td className="num">{s.length}</td>
                  {meta.horizons.map((h) => {
                    const v = s.map((x) => x.outcomes[String(h)]?.hit).filter((x) => x != null) as boolean[];
                    return <td key={h}><HitBar rate={v.length ? v.filter(Boolean).length / v.length : null} /></td>;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <h2>Porównanie wariantów analizy (model · prompt)</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Wariant</th>
              <th className="num">Filmy</th>
              {meta.horizons.map((h) => <th key={h}>+{h}d</th>)}
            </tr>
          </thead>
          <tbody>
            {meta.runs.map((run) => {
              const s = allSignals.filter((x) => x.runId === run.id);
              return (
                <tr key={run.id}>
                  <td>{run.provider} · <span className="muted">{run.model}</span> · {run.promptVersion.replace("recommendations_", "")}</td>
                  <td className="num">{run.videos}</td>
                  {meta.horizons.map((h) => {
                    const st = directionalStats(s, h);
                    return <td key={h}><HitBar rate={st.rate} /> <span className="muted small">n={st.n}</span></td>;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
