import { useData } from "../App";
import { HitBar } from "../components/ui";
import { directionalStats, fmtPct, REC_LABEL, REC_ORDER } from "../data";

export function StatsPage() {
  const { meta, signals, allSignals } = useData();

  return (
    <>
      <h1>Skuteczność sygnałów</h1>
      <p className="muted">
        Trafność kierunkowa: sygnał „kup” trafiony, gdy kurs wzrósł po N sesjach; „sprzedaj” – gdy spadł. Neutralne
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
