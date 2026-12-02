import { useMemo, useState } from "react";
import { useData } from "../App";
import { directionalStats, fmtDate, fmtPct, isCall, moveSince, plural, shortTermStats, stanceChanges, type Signal } from "../data";
import { sparkBands, sparkPoints, useAllPrices } from "../hooks";

/** Strona glowna: "co autor mowi teraz" - jedno zdanie na gorze, karty instrumentow nizej. */
export function NowPage() {
  const { meta, signals } = useData();
  const prices = useAllPrices(meta);
  const [showAll, setShowAll] = useState(false);

  const cards = useMemo(() => {
    return meta.instruments
      .map((inst) => {
        const sigs = signals.filter((s) => s.instrument === inst.key).sort((a, b) => a.publishedAt.localeCompare(b.publishedAt));
        const lastDir = [...sigs].reverse().find((s) => isCall(s) && s.entryPrice);
        const c = prices[inst.key];
        const move = lastDir ? moveSince(lastDir.entryDate, lastDir.entryPrice, c) : null;
        const right = move == null || !lastDir ? null : (move > 0) === (lastDir.score > 0);
        return { inst, sigs, lastDir, move, right, spark: sparkPoints(c), bands: sparkBands(c, sigs) };
      })
      .filter((x) => x.sigs.length)
      .sort((a, b) => b.sigs.length - a.sigs.length);
  }, [meta, signals, prices]);

  // "swieze" stanowiska: z ostatnich 30 dni
  const fresh = (s?: Signal) => !!s && Date.now() - Date.parse(s.publishedAt) < 30 * 86400000;
  const bulls = cards.filter((c) => fresh(c.lastDir) && c.lastDir!.score > 0).map((c) => c.inst.name);
  const bears = cards.filter((c) => fresh(c.lastDir) && c.lastDir!.score < 0).map((c) => c.inst.name);

  const lastVideo = meta.videos[0];
  const lastSigs = signals.filter((s) => s.videoId === lastVideo?.id);
  const lastDirCalls = lastSigs.filter(isCall);
  const hit = directionalStats(stanceChanges(signals), 20);
  const st = shortTermStats(signals, 5);

  return (
    <>
      <section className="hero">
        <div className="hero-label">Co autor mówi teraz · stanowiska z ostatnich 30 dni</div>
        <div className="hero-lines">
          <div><span className="hero-tag up">▲ Byczo</span> {bulls.length ? bulls.join(", ") : "–"}</div>
          <div><span className="hero-tag down">▼ Niedźwiedzio</span> {bears.length ? bears.join(", ") : "–"}</div>
        </div>
        <div className="hero-foot">
          {lastVideo && (
            <a href={`#/v/${lastVideo.id}`} className="hero-link">
              Ostatni film {fmtDate(lastVideo.publishedAt)}: „{lastVideo.title ?? lastVideo.channel}”
              {" · "}
              {lastDirCalls.length ? `${plural(lastDirCalls.length, "sygnał", "sygnały", "sygnałów")} kup/sprzedaj` : "bez wyraźnych sygnałów"} →
            </a>
          )}
          <a href="#/wyniki" className="hero-score">
            Trafność: krótko <b>{st.rate != null ? Math.round(st.rate * 100) : "–"}%</b>, pozycyjnie{" "}
            <b>{hit.rate != null ? Math.round(hit.rate * 100) : "–"}%</b> · wyniki →
          </a>
        </div>
      </section>

      <div className="muted small" style={{ margin: "4px 0 10px" }}>
        Tło wykresu: <span className="pos strong">zielone</span> gdy autor mówi „kup”, <span className="neg strong">czerwone</span> gdy „sprzedaj” – ostatnie 60 sesji.
      </div>
      <div className="card-grid">
        {cards.filter((c) => showAll || fresh(c.lastDir)).map(({ inst, lastDir, move, right, spark, bands }) => (
          <a key={inst.key} href={`#/i/${inst.slug}`} className="icard">
            <div className="icard-head">
              <b>{inst.name}</b>
              {lastDir && (
                <span className={`pill ${lastDir.score > 0 ? "pill-up" : "pill-down"}`}>{lastDir.score > 0 ? "▲ kup" : "▼ sprzedaj"}</span>
              )}
            </div>
            <svg viewBox="0 0 200 40" preserveAspectRatio="none" className="spark" aria-hidden="true">
              {bands.map((b, i) => (
                <rect key={i} x={b.x} y={0} width={b.width} height={40} className={b.up ? "band-up" : "band-down"} />
              ))}
              <polyline points={spark} />
            </svg>
            <div className="icard-foot">
              <span className="muted small">{lastDir ? `od ${fmtDate(lastDir.publishedAt)}` : "brak sygnału"}</span>
              <span className={right == null ? "muted small" : right ? "pos strong" : "neg strong"}>
                {lastDir ? (move == null ? "za wcześnie" : `${fmtPct(move)} ${right ? "✓" : "✗"}`) : ""}
              </span>
            </div>
          </a>
        ))}
      </div>
      <button type="button" className="btn link-btn" onClick={() => setShowAll(!showAll)}>
        {showAll ? "Tylko z ostatnich 30 dni" : `Pokaż wszystkie instrumenty (${cards.length})`}
      </button>
    </>
  );
}
