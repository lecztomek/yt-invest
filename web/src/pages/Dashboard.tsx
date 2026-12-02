import { useEffect, useMemo, useState } from "react";
import { useData } from "../App";
import { fmtDate, fmtPct, fmtPrice, fmtRate, loadPrices, type Candle, type Signal } from "../data";
import { simulate } from "../strategy";
import { RecBadge, SignalStrip, Stat } from "../components/ui";

export function Dashboard() {
  const { meta, signals, strategy } = useData();
  const [prices, setPrices] = useState<Record<string, Candle[]>>({});

  useEffect(() => {
    Promise.all(meta.instruments.map((i) => loadPrices(i.slug).then((c) => [i.key, c] as const))).then((all) =>
      setPrices(Object.fromEntries(all)),
    );
  }, [meta]);

  const byInstrument = useMemo(() => {
    const m = new Map<string, Signal[]>();
    for (const s of signals) {
      if (!m.has(s.instrument)) m.set(s.instrument, []);
      m.get(s.instrument)!.push(s);
    }
    for (const arr of m.values()) arr.sort((a, b) => a.publishedAt.localeCompare(b.publishedAt));
    return m;
  }, [signals]);

  const videoIds = new Set(signals.map((s) => s.videoId));
  const videos = meta.videos.filter((v) => videoIds.has(v.id));
  const lastVideo = videos[0];

  const rows = meta.instruments
    .map((inst) => {
      const sigs = byInstrument.get(inst.key) ?? [];
      const last = sigs[sigs.length - 1];
      const c = prices[inst.key];
      return { inst, sigs, last, strat: c ? simulate(sigs, c, strategy) : null };
    })
    .sort((a, b) => (b.last?.publishedAt ?? "").localeCompare(a.last?.publishedAt ?? ""));

  const withTrades = rows.filter((r) => r.strat && r.strat.trades.length);
  const beat = withTrades.filter((r) => r.strat!.totalRet! > r.strat!.holdRet!).length;
  const closed = withTrades.flatMap((r) => r.strat!.trades.filter((t) => t.exitDate));
  const openPos = withTrades.filter((r) => r.strat!.position).length;

  return (
    <>
      <section className="stats-row">
        <Stat label="Przeanalizowane filmy" value={String(videos.length)} sub={lastVideo ? `ostatni ${fmtDate(lastVideo.publishedAt)}` : undefined} />
        <Stat label="Sygnały kup/sprzedaj" value={String(signals.filter((s) => s.score !== 0).length)} sub={`+ ${signals.filter((s) => s.score === 0).length} neutralnych`} />
        <Stat
          label="Strategia vs kup i trzymaj"
          value={`${beat}/${withTrades.length}`}
          sub={`instrumentów, gdzie strategia wygrywa · ${strategy.label}`}
        />
        <Stat
          label="Zyskowne transakcje"
          value={fmtRate(closed.length ? closed.filter((t) => t.ret > 0).length / closed.length : null)}
          sub={`${closed.length} zamkniętych, ${openPos} otwartych pozycji`}
        />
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
              <th>Pozycja</th>
              <th className="num">Strategia</th>
              <th className="num hide-sm">Kup i trzymaj</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ inst, sigs, last, strat }) => (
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
                  {strat?.position ? (
                    <span className={`badge ${strat.position === "long" ? "badge-strong_buy" : "badge-strong_sell"}`}>
                      {strat.position === "long" ? "LONG" : "SHORT"}
                    </span>
                  ) : (
                    <span className="muted small">brak</span>
                  )}
                </td>
                <td className={`num ${strat?.trades.length ? (strat.totalRet! >= 0 ? "pos" : "neg") : "muted"}`}>
                  {strat?.trades.length ? fmtPct(strat.totalRet) : "–"}
                  <div className="muted small">{strat ? `${strat.trades.length} trans.` : ""}</div>
                </td>
                <td className="num hide-sm muted">{strat ? fmtPct(strat.holdRet) : "–"}</td>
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
