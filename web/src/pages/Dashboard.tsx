import { useMemo } from "react";
import { useData } from "../App";
import { directionalStats, fmtDate, fmtPct, fmtPrice, fmtRate, type Signal } from "../data";
import { HitBar, RecBadge, SignalStrip, Stat } from "../components/ui";

export function Dashboard() {
  const { meta, signals, horizon } = useData();

  const byInstrument = useMemo(() => {
    const m = new Map<string, Signal[]>();
    for (const s of signals) {
      if (!m.has(s.instrument)) m.set(s.instrument, []);
      m.get(s.instrument)!.push(s);
    }
    for (const arr of m.values()) arr.sort((a, b) => a.publishedAt.localeCompare(b.publishedAt));
    return m;
  }, [signals]);

  const overall = directionalStats(signals, horizon);
  const videoIds = new Set(signals.map((s) => s.videoId));
  const videos = meta.videos.filter((v) => videoIds.has(v.id));
  const lastVideo = videos[0];

  const rows = meta.instruments
    .map((inst) => {
      const sigs = byInstrument.get(inst.key) ?? [];
      const last = sigs[sigs.length - 1];
      return { inst, sigs, last, stats: directionalStats(sigs, horizon) };
    })
    .sort((a, b) => (b.last?.publishedAt ?? "").localeCompare(a.last?.publishedAt ?? ""));

  return (
    <>
      <section className="stats-row">
        <Stat label="Przeanalizowane filmy" value={String(videos.length)} sub={lastVideo ? `ostatni ${fmtDate(lastVideo.publishedAt)}` : undefined} />
        <Stat label="Sygnały kup/sprzedaj" value={String(signals.filter((s) => s.score !== 0).length)} sub={`+ ${signals.filter((s) => s.score === 0).length} neutralnych`} />
        <Stat label={`Trafność po ${horizon} sesjach`} value={fmtRate(overall.rate)} sub={`${overall.hits}/${overall.n} sygnałów kierunkowych`} />
        <Stat label="Śr. wynik sygnału" value={fmtPct(overall.avgRet, 2)} sub="zwrot w kierunku rekomendacji" />
      </section>

      <h2>Instrumenty</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Instrument</th>
              <th>Ostatnia rekomendacja</th>
              <th className="hide-sm">Historia sygnałów</th>
              <th className="num hide-sm">Kurs</th>
              <th>Trafność ({horizon}d)</th>
              <th className="num hide-sm">Śr. wynik</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ inst, sigs, last, stats }) => (
              <tr key={inst.key} className="clickable" onClick={() => (location.hash = `#/i/${inst.slug}`)}>
                <td>
                  <a href={`#/i/${inst.slug}`} className="strong">{inst.name}</a>
                  <div className="muted small">{inst.group}</div>
                </td>
                <td>
                  <RecBadge rec={last?.rec} />
                  {last && <div className="muted small">{fmtDate(last.publishedAt)}</div>}
                </td>
                <td className="hide-sm">
                  <SignalStrip recs={sigs.slice(-16).map((s) => s.rec)} />
                </td>
                <td className="num hide-sm">{fmtPrice(inst.lastClose)}</td>
                <td>
                  <HitBar rate={stats.rate} />
                  <div className="muted small">{stats.n} sygn.</div>
                </td>
                <td className={`num hide-sm ${stats.avgRet == null ? "" : stats.avgRet >= 0 ? "pos" : "neg"}`}>
                  {fmtPct(stats.avgRet, 2)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Ostatnie filmy</h2>
      <div className="video-list">
        {videos.slice(0, 12).map((v) => {
          const vs = signals.filter((s) => s.videoId === v.id && s.score !== 0);
          return (
            <a key={v.id} href={`#/v/${v.id}`} className="video-card">
              <img src={`https://i.ytimg.com/vi/${v.id}/mqdefault.jpg`} alt="" loading="lazy" />
              <div className="video-body">
                {v.title && <div className="video-title">{v.title}</div>}
                <div className="muted small">{v.channel} · {fmtDate(v.publishedAt)}</div>
                <div className="chips">
                  {vs.slice(0, 6).map((s) => (
                    <span key={s.instrument} className={`chip chip-${s.rec}`}>
                      {s.score > 0 ? "▲" : "▼"} {meta.instruments.find((i) => i.key === s.instrument)?.name ?? s.instrument}
                    </span>
                  ))}
                  {vs.length === 0 && <span className="muted small">bez sygnałów kierunkowych</span>}
                  {vs.length > 6 && <span className="muted small">+{vs.length - 6}</span>}
                </div>
              </div>
            </a>
          );
        })}
      </div>
    </>
  );
}
