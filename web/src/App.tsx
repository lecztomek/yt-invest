import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { loadAll, type Meta, type Signal } from "./data";
import { Dashboard } from "./pages/Dashboard";
import { InstrumentPage } from "./pages/InstrumentPage";
import { VideoPage } from "./pages/VideoPage";
import { StatsPage } from "./pages/StatsPage";
import { StatusPage } from "./pages/StatusPage";
import { STRATEGIES, type StrategyRules } from "./strategy";

interface Ctx {
  meta: Meta;
  allSignals: Signal[];
  signals: Signal[]; // przefiltrowane do wybranego wariantu analizy
  runId: string;
  horizon: number;
  strategy: StrategyRules;
}
const DataCtx = createContext<Ctx | null>(null);
export const useData = () => useContext(DataCtx)!;

function useHashRoute() {
  const [hash, setHash] = useState(() => window.location.hash.slice(1) || "/");
  useEffect(() => {
    const on = () => {
      setHash(window.location.hash.slice(1) || "/");
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

function readPref(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function writePref(key: string, v: string) {
  try {
    localStorage.setItem(key, v);
  } catch {
    /* ignore */
  }
}

export function App() {
  const [data, setData] = useState<{ meta: Meta; signals: Signal[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(readPref("runId"));
  const [horizon, setHorizon] = useState<number>(Number(readPref("horizon")) || 5);
  const [strategyId, setStrategyId] = useState<string>(readPref("strategy") || STRATEGIES[0].id);
  const route = useHashRoute();

  useEffect(() => {
    loadAll().then(setData).catch((e) => setError(String(e)));
  }, []);

  const ctx = useMemo<Ctx | null>(() => {
    if (!data) return null;
    const valid = data.meta.runs.some((r) => r.id === runId);
    const rid = valid && runId ? runId : data.meta.defaultRunId;
    return {
      meta: data.meta,
      allSignals: data.signals,
      signals: data.signals.filter((s) => s.runId === rid),
      runId: rid,
      horizon,
      strategy: STRATEGIES.find((s) => s.id === strategyId) ?? STRATEGIES[0],
    };
  }, [data, runId, horizon, strategyId]);

  if (error) return <div className="page"><p className="error">Nie udało się wczytać danych: {error}</p></div>;
  if (!ctx) return <div className="page"><p className="muted">Ładowanie…</p></div>;

  const [, section, param] = route.split("/");
  let page;
  if (section === "i" && param) page = <InstrumentPage slug={decodeURIComponent(param)} />;
  else if (section === "v" && param) page = <VideoPage id={decodeURIComponent(param)} />;
  else if (section === "stats") page = <StatsPage />;
  else if (section === "status") page = <StatusPage />;
  else page = <Dashboard />;

  return (
    <DataCtx.Provider value={ctx}>
      <header className="topbar">
        <div className="topbar-inner">
          <a href="#/" className="brand">
            <span className="logo" /> YT Invest
          </a>
          <nav>
            <a href="#/" className={!section ? "active" : ""}>Przegląd</a>
            <a href="#/stats" className={section === "stats" ? "active" : ""}>Skuteczność</a>
            <a href="#/status" className={section === "status" ? "active" : ""}>Stan danych</a>
          </nav>
          <div className="controls">
            <label>
              Analiza
              <select
                value={ctx.runId}
                onChange={(e) => {
                  setRunId(e.target.value);
                  writePref("runId", e.target.value);
                }}
              >
                {ctx.meta.runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.provider} · {r.promptVersion.replace("recommendations_", "")} ({r.videos} film.)
                  </option>
                ))}
              </select>
            </label>
            <label>
              Strategia
              <select
                value={ctx.strategy.id}
                onChange={(e) => {
                  setStrategyId(e.target.value);
                  writePref("strategy", e.target.value);
                }}
              >
                {STRATEGIES.map((s) => (
                  <option key={s.id} value={s.id}>{s.label}</option>
                ))}
              </select>
            </label>
            <label>
              Horyzont
              <select
                value={horizon}
                onChange={(e) => {
                  setHorizon(Number(e.target.value));
                  writePref("horizon", e.target.value);
                }}
              >
                {ctx.meta.horizons.map((h) => (
                  <option key={h} value={h}>
                    {h} {h === 1 ? "sesja" : h < 5 ? "sesje" : "sesji"}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
      </header>
      <main className="page">{page}</main>
      <footer className="footer">
        Dane wygenerowane {new Date(ctx.meta.generatedAt).toLocaleString("pl-PL")} · Ceny: Yahoo Finance · To nie jest
        porada inwestycyjna.
      </footer>
    </DataCtx.Provider>
  );
}
