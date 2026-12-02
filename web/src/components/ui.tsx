import type { Outcome, Rec } from "../data";
import { REC_LABEL, fmtPct } from "../data";

export function RecBadge({ rec }: { rec: Rec | null | undefined }) {
  if (!rec) return <span className="badge badge-none">brak</span>;
  return <span className={`badge badge-${rec}`}>{REC_LABEL[rec]}</span>;
}

export function OutcomeCell({ o }: { o: Outcome | undefined }) {
  if (!o || o.ret == null) return <td className="num muted">–</td>;
  const cls = o.hit == null ? "" : o.hit ? "hit" : "miss";
  return (
    <td className={`num ${cls}`}>
      {fmtPct(o.ret)} <span className="mark">{o.hit == null ? "" : o.hit ? "✓" : "✗"}</span>
    </td>
  );
}

export function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

/** Mini pasek ostatnich sygnalow (najnowszy po prawej). */
export function SignalStrip({ recs }: { recs: Rec[] }) {
  return (
    <span className="strip" aria-label="ostatnie sygnały">
      {recs.map((r, i) => (
        <span key={i} className={`dot dot-${r}`} title={REC_LABEL[r]} />
      ))}
    </span>
  );
}

export function HitBar({ rate }: { rate: number | null }) {
  if (rate == null) return <span className="muted">–</span>;
  const pct = Math.round(rate * 100);
  return (
    <span className="hitbar">
      <span className="hitbar-track">
        <span className={`hitbar-fill ${pct >= 50 ? "good" : "bad"}`} style={{ width: `${pct}%` }} />
      </span>
      <span className="hitbar-label">{pct}%</span>
    </span>
  );
}
