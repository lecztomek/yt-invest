import { useData } from "../App";
import { OutcomeCell, RecBadge, SignalExtras } from "../components/ui";
import { fmtDate, fmtPrice } from "../data";

export function VideoPage({ id }: { id: string }) {
  const { meta, signals, allSignals, horizon } = useData();
  const video = meta.videos.find((v) => v.id === id);
  const sigs = signals.filter((s) => s.videoId === id).sort((a, b) => b.score - a.score);
  const otherRuns = new Set(allSignals.filter((s) => s.videoId === id).map((s) => s.runId));

  if (!video) return <p>Nie znaleziono filmu.</p>;
  const instName = (k: string) => meta.instruments.find((i) => i.key === k);

  return (
    <>
      <div className="crumbs"><a href="#/">Przegląd</a> / film</div>
      <div className="video-hero">
        <a href={video.url} target="_blank" rel="noreferrer" className="video-thumb">
          <img src={`https://i.ytimg.com/vi/${video.id}/hqdefault.jpg`} alt="miniatura filmu" />
          <span className="play">▶ Otwórz na YouTube</span>
        </a>
        <div>
          <h1>{video.title ?? video.channel}</h1>
          <p className="muted">{video.channel} · opublikowano {fmtDate(video.publishedAt)}</p>
          <p className="muted small">
            Wariant analizy ma {sigs.length} wzmianek o instrumentach.
            {otherRuns.size > 1 && ` Film przeanalizowano też w ${otherRuns.size - 1} innych wariantach (zmień w menu „Analiza”).`}
          </p>
        </div>
      </div>

      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Instrument</th>
              <th>Rekomendacja</th>
              <th>Uzasadnienie</th>
              <th className="num hide-sm">Wejście</th>
              {meta.horizons.map((h) => (
                <th key={h} className={`num ${h === horizon ? "hl" : ""}`}>+{h}d</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sigs.map((s) => {
              const inst = instName(s.instrument);
              return (
                <tr key={s.instrument}>
                  <td><a href={`#/i/${inst?.slug}`} className="strong">{inst?.name ?? s.instrument}</a></td>
                  <td><RecBadge rec={s.rec} /></td>
                  <td className="reason">{s.reason}<SignalExtras s={s} /></td>
                  <td className="num hide-sm">{fmtPrice(s.entryPrice)}</td>
                  {meta.horizons.map((h) => <OutcomeCell key={h} o={s.outcomes[String(h)]} />)}
                </tr>
              );
            })}
            {sigs.length === 0 && (
              <tr><td colSpan={4 + meta.horizons.length} className="muted center">Brak rekomendacji w tym wariancie analizy.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
