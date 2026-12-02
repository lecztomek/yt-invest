#!/usr/bin/env python3
"""Eksport rekomendacji z SQLite + cen instrumentow do JSON-ow dla strony (web/public/data).

Uzycie:
    python export_site_data.py --db transcripts.db --out web/public/data

Ceny sa pobierane z Yahoo Finance (chart API) i cache'owane w tabeli `prices` w tej samej bazie,
wiec kolejne uruchomienia dociagaja tylko brakujace dni.
"""
import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# instrument (tak jak w llm_recommendations) -> ticker Yahoo, nazwa wyswietlana, grupa
INSTRUMENTS: dict[str, dict] = {
    "sp500": {"ticker": "^GSPC", "name": "S&P 500", "group": "Indeksy"},
    "dax": {"ticker": "^GDAXI", "name": "DAX", "group": "Indeksy"},
    "gold": {"ticker": "GC=F", "name": "Złoto", "group": "Surowce"},
    "silver": {"ticker": "SI=F", "name": "Srebro", "group": "Surowce"},
    "oil": {"ticker": "CL=F", "name": "Ropa WTI", "group": "Surowce"},
    "btc": {"ticker": "BTC-USD", "name": "Bitcoin", "group": "Krypto"},
    "eth": {"ticker": "ETH-USD", "name": "Ethereum", "group": "Krypto"},
    "microsoft": {"ticker": "MSFT", "name": "Microsoft", "group": "Akcje"},
    "amazon": {"ticker": "AMZN", "name": "Amazon", "group": "Akcje"},
    "nvidia": {"ticker": "NVDA", "name": "Nvidia", "group": "Akcje"},
    "dolar": {"ticker": "DX-Y.NYB", "name": "Indeks dolara (DXY)", "group": "Waluty"},
    "euro": {"ticker": "EURUSD=X", "name": "EUR/USD", "group": "Waluty"},
    "us 10years bonds": {"ticker": "ZN=F", "name": "US 10Y (futures, cena)", "group": "Obligacje"},
    "us 2years bonds": {"ticker": "ZT=F", "name": "US 2Y (futures, cena)", "group": "Obligacje"},
}

REC_SCORE = {"strong_buy": 2, "weak_buy": 1, "pass": 0, "weak_sell": -1, "strong_sell": -2}
HORIZONS = [1, 5, 20]  # w sesjach
PASS_BAND = 0.01  # |zwrot| < 1% => "pass" trafiony
PRICE_HISTORY_DAYS_BEFORE = 120
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; yt-invest/1.0)"}


def init_prices_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prices (
            ticker TEXT NOT NULL,
            date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL NOT NULL,
            PRIMARY KEY (ticker, date)
        )
        """
    )
    conn.commit()


def fetch_yahoo(ticker: str, start: datetime, end: datetime) -> list[tuple]:
    params = {
        "period1": int(start.timestamp()),
        "period2": int(end.timestamp()),
        "interval": "1d",
        "includePrePost": "false",
    }
    last_err = None
    for attempt in range(5):
        try:
            r = requests.get(YAHOO_URL.format(ticker=ticker), params=params, headers=HEADERS, timeout=30)
            if r.status_code == 429:
                raise RuntimeError("429 rate limit")
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            ts = res.get("timestamp") or []
            q = res["indicators"]["quote"][0]
            gmtoffset = res.get("meta", {}).get("gmtoffset", 0)
            rows = []
            for i, t in enumerate(ts):
                c = q["close"][i]
                if c is None:
                    continue
                d = datetime.fromtimestamp(t + gmtoffset, tz=timezone.utc).date().isoformat()
                rows.append((ticker, d, q["open"][i], q["high"][i], q["low"][i], c))
            return rows
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Nie udalo sie pobrac {ticker}: {last_err}")


def update_prices(conn: sqlite3.Connection, ticker: str, start: datetime) -> None:
    row = conn.execute("SELECT MIN(date), MAX(date) FROM prices WHERE ticker = ?", (ticker,)).fetchone()
    now = datetime.now(timezone.utc)
    if row[0] and row[0] <= start.date().isoformat():
        # mamy historie - odswiez tylko ostatnie dni (ostatnia swieca mogla byc niepelna)
        fetch_from = datetime.fromisoformat(row[1]).replace(tzinfo=timezone.utc) - timedelta(days=5)
    else:
        fetch_from = start
    rows = fetch_yahoo(ticker, fetch_from, now + timedelta(days=1))
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO prices (ticker, date, open, high, low, close) VALUES (?,?,?,?,?,?)",
            rows,
        )
    print(f"[OK] {ticker}: {len(rows)} swiec od {fetch_from.date()}")


def load_prices(conn: sqlite3.Connection, ticker: str) -> list[dict]:
    return [
        {"time": d, "open": o, "high": h, "low": l, "close": c}
        for d, o, h, l, c in conn.execute(
            "SELECT date, open, high, low, close FROM prices WHERE ticker = ? ORDER BY date", (ticker,)
        )
    ]


def pick_default_run(conn: sqlite3.Connection) -> tuple[str, str]:
    """Wariant (provider, prompt_version) z najwieksza liczba przeanalizowanych filmow."""
    row = conn.execute(
        """
        SELECT provider, prompt_version, COUNT(DISTINCT youtube_video_id) AS n, MAX(created_at)
        FROM llm_recommendations GROUP BY 1, 2 ORDER BY n DESC, 4 DESC LIMIT 1
        """
    ).fetchone()
    return row[0], row[1]


def entry_index(prices: list[dict], published_at: str) -> int | None:
    """Indeks pierwszej swiecy, ktorej zamkniecie nastepuje po publikacji filmu (wejscie po close)."""
    pub_date = published_at[:10]
    for i, p in enumerate(prices):
        if p["time"] >= pub_date:
            return i
    return None


def evaluate(rec: str | None, ret: float | None) -> bool | None:
    if rec is None or ret is None:
        return None
    score = REC_SCORE[rec]
    if score == 0:
        return abs(ret) < PASS_BAND
    return (ret > 0) == (score > 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="transcripts.db")
    ap.add_argument("--out", default="web/public/data")
    ap.add_argument("--skip-prices", action="store_true", help="Nie pobieraj cen, uzyj tylko cache z bazy")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    init_prices_table(conn)

    first_pub = conn.execute("SELECT MIN(published_at) FROM llm_recommendations").fetchone()[0]
    start = datetime.fromisoformat(first_pub) - timedelta(days=PRICE_HISTORY_DAYS_BEFORE)

    default_provider, default_prompt = pick_default_run(conn)

    # --- wideo
    videos = {}
    has_title = any(r[1] == "title" for r in conn.execute("PRAGMA table_info(transcripts)"))
    title_col = "title" if has_title else "NULL AS title"
    for r in conn.execute(
        f"SELECT youtube_video_id, channel_name, published_at, video_url, language_code, {title_col} FROM transcripts"
    ):
        videos[r["youtube_video_id"]] = {
            "id": r["youtube_video_id"],
            "channel": r["channel_name"],
            "publishedAt": r["published_at"],
            "url": r["video_url"],
            "lang": r["language_code"],
            "title": r["title"],
        }

    # --- warianty analizy (provider/model/prompt)
    runs = [
        {
            "provider": r[0],
            "model": r[1],
            "promptVersion": r[2],
            "videos": r[3],
            "id": f"{r[0]}:{r[2]}",
        }
        for r in conn.execute(
            """SELECT provider, MAX(provider_model), prompt_version, COUNT(DISTINCT youtube_video_id)
               FROM llm_recommendations GROUP BY provider, prompt_version ORDER BY 4 DESC"""
        )
    ]

    instruments_meta = []
    all_signals = []

    for key, meta in INSTRUMENTS.items():
        ticker = meta["ticker"]
        if not args.skip_prices:
            try:
                update_prices(conn, ticker, start)
            except Exception as e:  # noqa: BLE001
                print(f"[WARN] {e}", file=sys.stderr)
        prices = load_prices(conn, ticker)

        signals = []
        for r in conn.execute(
            """
            SELECT youtube_video_id, provider, provider_model, prompt_version, recommendation, reason,
                   channel_name, published_at
            FROM llm_recommendations
            WHERE instrument = ? AND coverage_status = 'mentioned' AND recommendation IS NOT NULL
            ORDER BY published_at
            """,
            (key,),
        ):
            idx = entry_index(prices, r["published_at"]) if prices and r["published_at"] else None
            entry = prices[idx]["close"] if idx is not None else None
            outcomes = {}
            for h in HORIZONS:
                ret = None
                if idx is not None and idx + h < len(prices):
                    exit_ = prices[idx + h]["close"]
                    ret = (exit_ - entry) / entry
                outcomes[str(h)] = {
                    "ret": round(ret, 5) if ret is not None else None,
                    "hit": evaluate(r["recommendation"], ret),
                }
            sig = {
                "instrument": key,
                "videoId": r["youtube_video_id"],
                "provider": r["provider"],
                "model": r["provider_model"],
                "promptVersion": r["prompt_version"],
                "runId": f"{r['provider']}:{r['prompt_version']}",
                "rec": r["recommendation"],
                "score": REC_SCORE[r["recommendation"]],
                "reason": r["reason"],
                "channel": r["channel_name"],
                "publishedAt": r["published_at"],
                "entryDate": prices[idx]["time"] if idx is not None else None,
                "entryPrice": entry,
                "outcomes": outcomes,
            }
            signals.append(sig)
        all_signals.extend(signals)

        (out / "prices").mkdir(exist_ok=True)
        fname = key.replace(" ", "_")
        (out / "prices" / f"{fname}.json").write_text(json.dumps(prices, separators=(",", ":")), encoding="utf-8")
        instruments_meta.append(
            {
                "key": key,
                "slug": fname,
                "name": meta["name"],
                "ticker": ticker,
                "group": meta["group"],
                "signalCount": len(signals),
                "lastClose": prices[-1]["close"] if prices else None,
                "lastDate": prices[-1]["time"] if prices else None,
            }
        )

    meta_out = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "defaultRunId": f"{default_provider}:{default_prompt}",
        "horizons": HORIZONS,
        "passBand": PASS_BAND,
        "runs": runs,
        "instruments": instruments_meta,
        "videos": sorted(videos.values(), key=lambda v: v["publishedAt"] or "", reverse=True),
    }
    (out / "meta.json").write_text(json.dumps(meta_out, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "signals.json").write_text(json.dumps(all_signals, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[OK] Zapisano {len(all_signals)} sygnalow, {len(instruments_meta)} instrumentow -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
