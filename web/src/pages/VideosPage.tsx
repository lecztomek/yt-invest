import { useMemo } from "react";
import { useData } from "../App";
import { fmtDate, fmtPct, fmtPrice, isCall, LEVEL_LABEL, moveSince, REC_LABEL, SHORT_LABEL, STATEMENT_LABEL, type Signal } from "../data";
import { useAllPrices } from "../hooks";
import { levelStatus } from "../levels";

/** Filmy: lista (jak feed) + szczegoly wybranego: sygnaly, ruch od filmu, poziomy cenowe i co sie z nimi stalo. */
export function VideosPage({ id }: { id: string | null }) {
  const { meta, signals } = useData();
  const prices = useAllPrices(meta);
  const byVideo = useMemo(() => {
    const m = new Map<string, Signal[]>();
    for (const s of signals) {
      if (!m.has(s.videoId)) m.set(s.videoId, []);
      m.get(s.videoId)!.push(s);
    }
    return m;
  }, [signals]);
  const videos = meta.videos.filter((v) => byVideo.has(v.id));
  const selected = videos.find((v) => v.id === id) ?? videos[0];
  const name = (k: string) => meta.instruments.find((i) => i.key === k)?.name ?? k;

  return (
    <div className="videos-layout">
      <div className="card video-feed">
        {videos.map((v) => {
          const sigs = byVideo.get(v.id) ?? [];
          const dir = sigs.filter(isCall);
          const neutral = sigs.length - dir.length;
          const d = new Date(v.publishedAt);
          return (
            <a key={v.id} href={`#/v/${v.id}`} className={`feed-row ${v.id === selected?.id ? "selected" : ""}`}>
              <span className="feed-date">
                <b>{d.getDate()}</b>
                <span>{d.toLocaleDateString("pl-PL", { month: "short" })}</span>
              </span>
              <span className="feed-body">
                <span className="feed-title">{v.title ?? v.channel}</span>
                <span className="feed-chips">
                  {dir.slice(0, 5).map((s) => (
                    <span key={s.instrument} className={`pill ${s.score > 0 ? "pill-up" : "pill-down"}`}>
                      {s.score > 0 ? "▲" : "▼"} {name(s.instrument)}
                    </span>
                  ))}
                  {dir.length > 5 && <span className="muted small">+{dir.length - 5}</span>}
                  {neutral > 0 && <span className="pill">{neutral}× bez sygnału</span>}
                </span>
              </span>
            </a>
          );
        })}
      </div>

      {selected && (
        <div className="video-detail">
          <div className="card pad">
            <div className="muted small">{fmtDate(selected.publishedAt)} · {selected.channel}</div>
            <h1 className="detail-title">{selected.title ?? selected.channel}</h1>
            <a href={selected.url} target="_blank" rel="noreferrer" className="link">Otwórz na YouTube ↗</a>
          </div>

          <div className="card pad">
            <h2>Sygnały z tego filmu</h2>
            {(byVideo.get(selected.id) ?? []).filter(isCall).length === 0 && (
              <div className="muted small">Brak wyraźnych sygnałów kup/sprzedaj – autor głównie opisywał rynek.</div>
            )}
            {[...(byVideo.get(selected.id) ?? [])]
              .filter(isCall)
              .sort((a, b) => Math.abs(b.score) - Math.abs(a.score))
              .map((s) => {
                const c = prices[s.instrument];
                const move = moveSince(s.entryDate, s.entryPrice, c);
                const right = !isCall(s) || move == null ? null : (move > 0) === (s.score > 0);
                return (
                  <div key={s.instrument} className="said-row">
                    <div className="said-head">
                      <a href={`#/i/${meta.instruments.find((i) => i.key === s.instrument)?.slug}`} className="strong">{name(s.instrument)}</a>
                      <span className={`pill ${!isCall(s) ? "" : s.score > 0 ? "pill-up" : "pill-down"}`}>{REC_LABEL[s.rec]}</span>
                      {s.statementType && <span className={`stype stype-${s.statementType}`}>{STATEMENT_LABEL[s.statementType]}</span>}
                      {s.shortTerm && <span className="muted small">{SHORT_LABEL[s.shortTerm]}</span>}
                      <span className={`said-move ${right == null ? "muted" : right ? "pos" : "neg"}`}>
                        {move == null ? "za wcześnie na ocenę" : <>od filmu {fmtPct(move)} {right == null ? "" : right ? "✓" : "✗"}</>}
                      </span>
                    </div>
                    <div className="said-reason">{s.reason}</div>
                    {s.levels && s.levels.length > 0 && c && (
                      <div className="said-levels">
                        {s.levels.map((l, i) => {
                          const st = levelStatus(l, s, c);
                          return (
                            <span key={i} className={`lvl lvl-${st?.outcome ?? "untouched"}`} title={st?.date ? `od ${fmtDate(st.date)}` : undefined}>
                              {LEVEL_LABEL[l.type]} {fmtPrice(l.price)}{l.corrected ? "*" : ""} → {st?.label ?? "–"}
                            </span>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            {(byVideo.get(selected.id) ?? []).some((s) => !isCall(s)) && (
              <details className="more">
                <summary>Pozostałe wzmianki ({(byVideo.get(selected.id) ?? []).filter((s) => !isCall(s)).length})</summary>
                {(byVideo.get(selected.id) ?? []).filter((s) => !isCall(s)).map((s) => (
                  <div key={s.instrument} className="said-row">
                    <b>{name(s.instrument)}</b> <span className="muted small">{s.statementType ? STATEMENT_LABEL[s.statementType] : "neutralnie"}</span>
                    <div className="said-reason">{s.reason}</div>
                  </div>
                ))}
              </details>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
