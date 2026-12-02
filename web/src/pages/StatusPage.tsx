import { useEffect, useState } from "react";
import { fmtDate } from "../data";

interface Status {
  generatedAt: string;
  promptVersion: string;
  backfillDays: number;
  limits: Record<string, number>;
  models: { transcribe: string; analyze: string };
  sources: { source: "youtube" | "gemini"; n: number; oldest: string; newest: string; last_added: string }[];
  pendingAnalyses: number;
  runs: { id: string; provider: string; model: string; promptVersion: string; videos: number }[];
  history: {
    id: number; stage: string; finished_at: string; ok: number; failed: number;
    pending: number | null; cost_usd: number | null; note: string | null; run_url: string | null;
  }[];
  failures: { youtube_video_id: string; stage: string; error: string; attempts: number; last_attempt_at: string }[];
  recentCostUsd: number;
  actionsUrl: string;
}

const STAGE: Record<string, string> = {
  "transcripts-youtube": "Transkrypcje – napisy YouTube (Twój komputer)",
  "transcripts-gemini": "Transkrypcje – Gemini z linku",
  analyze: "Analiza rekomendacji",
};

function ago(iso: string) {
  const min = Math.round((Date.now() - Date.parse(iso)) / 60000);
  if (min < 60) return `${min} min temu`;
  if (min < 48 * 60) return `${Math.round(min / 60)} h temu`;
  return `${Math.round(min / 1440)} dni temu`;
}

function fmtTime(iso: string) {
  return new Date(iso).toLocaleString("pl-PL", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function StatusPage() {
  const [s, setS] = useState<Status | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    fetch("data/status.json")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setS)
      .catch(() => setErr(true));
  }, []);

  if (err) return <p className="muted">Brak pliku stanu – pojawi się po najbliższym przebiegu pipeline’u.</p>;
  if (!s) return <p className="muted">Ładowanie…</p>;

  const yt = s.sources.find((x) => x.source === "youtube");
  const gm = s.sources.find((x) => x.source === "gemini");
  const total = (yt?.n ?? 0) + (gm?.n ?? 0);
  const current = s.runs.find((r) => r.id === `gemini:${s.promptVersion}`);

  return (
    <>
      <h1>Stan danych</h1>
      <p className="muted">
        Strona odświeża się po każdym przebiegu (ostatnio {ago(s.generatedAt)}, {fmtTime(s.generatedAt)}).
        Bieżące przebiegi na żywo: <a href={s.actionsUrl} target="_blank" rel="noreferrer" className="link">GitHub Actions ↗</a>
      </p>

      <section className="stats-row">
        <div className="stat">
          <div className="stat-label">Filmy w bazie</div>
          <div className="stat-value">{total}</div>
          <div className="stat-sub">
            {fmtDate(([yt?.oldest, gm?.oldest].filter(Boolean) as string[]).sort()[0])} –{" "}
            {fmtDate(([yt?.newest, gm?.newest].filter(Boolean) as string[]).sort().reverse()[0])}
          </div>
        </div>
        <div className="stat">
          <div className="stat-label">Źródło transkrypcji</div>
          <div className="stat-value">{yt?.n ?? 0} / {gm?.n ?? 0}</div>
          <div className="stat-sub">napisy YouTube / Gemini z linku</div>
        </div>
        <div className="stat">
          <div className="stat-label">Przeanalizowane ({s.promptVersion.replace("recommendations_", "")})</div>
          <div className="stat-value">{current?.videos ?? 0}</div>
          <div className="stat-sub">
            {s.pendingAnalyses > 0 ? `${s.pendingAnalyses} czeka w kolejce (ostatnie ${s.backfillDays} dni)` : "kolejka pusta"}
          </div>
        </div>
        <div className="stat">
          <div className="stat-label">Koszt Gemini (ostatnie przebiegi)</div>
          <div className="stat-value">${s.recentCostUsd.toFixed(2)}</div>
          <div className="stat-sub">szacunek; dokładnie w AI Studio → Billing</div>
        </div>
      </section>

      <h2>Jak powstają dane</h2>
      <div className="card pipeline">
        <div className="step">
          <div className="step-n">1</div>
          <div>
            <b>Lista filmów</b>
            <div className="muted small">RSS kanału + YouTube Data API (ostatnie {s.backfillDays} dni)</div>
          </div>
        </div>
        <div className="step">
          <div className="step-n">2</div>
          <div>
            <b>Transkrypcja</b>
            <div className="muted small">
              Napisy YouTube z Twojego komputera (co 3 h); jeśli brak po kilku godzinach – Gemini „ogląda” film z linku
              ({s.models.transcribe}), maks. {s.limits.daily_limit_gemini_transcripts}/dzień
            </div>
          </div>
        </div>
        <div className="step">
          <div className="step-n">3</div>
          <div>
            <b>Analiza</b>
            <div className="muted small">
              {s.models.analyze}, prompt {s.promptVersion.replace("recommendations_", "")}, maks. {s.limits.daily_limit_analyses}/dzień
            </div>
          </div>
        </div>
        <div className="step">
          <div className="step-n">4</div>
          <div>
            <b>Strona</b>
            <div className="muted small">ceny z Yahoo Finance, wyniki sygnałów, publikacja</div>
          </div>
        </div>
      </div>

      <h2>Historia przebiegów</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Kiedy</th>
              <th>Etap</th>
              <th className="num">Zrobione</th>
              <th className="num">Błędy</th>
              <th className="num">W kolejce</th>
              <th className="num">Koszt</th>
              <th>Uwagi</th>
            </tr>
          </thead>
          <tbody>
            {s.history.map((h) => (
              <tr key={h.id}>
                <td>
                  {h.run_url ? <a href={h.run_url} target="_blank" rel="noreferrer" className="link">{fmtTime(h.finished_at)}</a> : fmtTime(h.finished_at)}
                </td>
                <td>{STAGE[h.stage] ?? h.stage}</td>
                <td className="num">{h.ok}</td>
                <td className={`num ${h.failed ? "neg" : "muted"}`}>{h.failed}</td>
                <td className="num muted">{h.pending ?? "–"}</td>
                <td className="num muted">{h.cost_usd != null ? `$${h.cost_usd.toFixed(3)}` : "–"}</td>
                <td className="muted small">{h.note ?? ""}</td>
              </tr>
            ))}
            {s.history.length === 0 && (
              <tr><td colSpan={7} className="muted center">Historia zacznie się zapisywać od najbliższego przebiegu.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {s.failures.length > 0 && (
        <>
          <h2>Filmy z błędami</h2>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Film</th><th>Etap</th><th className="num">Prób</th><th>Błąd</th></tr>
              </thead>
              <tbody>
                {s.failures.map((f) => (
                  <tr key={f.youtube_video_id}>
                    <td><a href={`https://www.youtube.com/watch?v=${f.youtube_video_id}`} target="_blank" rel="noreferrer" className="link">{f.youtube_video_id}</a></td>
                    <td>{f.stage}</td>
                    <td className="num">{f.attempts}</td>
                    <td className="muted small reason">{f.error.slice(0, 160)}</td>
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
