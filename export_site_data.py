#!/usr/bin/env python3
"""Etap 3: rekomendacje z bazy + ceny z Yahoo Finance -> JSON-y strony (web/public/data).

Uruchamiane przez `python pipeline.py export`. Ceny sa pobierane w calosci przy kazdym eksporcie
(14 zapytan), wiec baza trzyma tylko filmy i analizy.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "web" / "public" / "data"

# instrument (tak jak w llm_recommendations) -> ticker Yahoo, nazwa wyswietlana, grupa
INSTRUMENTS: dict[str, dict] = {
    "sp500": {"ticker": "^GSPC", "name": "S&P 500", "group": "Indeksy"},
    "nasdaq": {"ticker": "^NDX", "name": "Nasdaq 100", "group": "Indeksy"},
    "dax": {"ticker": "^GDAXI", "name": "DAX", "group": "Indeksy"},
    "gold": {"ticker": "GC=F", "name": "Złoto", "group": "Surowce"},
    "silver": {"ticker": "SI=F", "name": "Srebro", "group": "Surowce"},
    "oil": {"ticker": "CL=F", "name": "Ropa WTI", "group": "Surowce"},
    "btc": {"ticker": "BTC-USD", "name": "Bitcoin", "group": "Krypto"},
    "eth": {"ticker": "ETH-USD", "name": "Ethereum", "group": "Krypto"},
    "microsoft": {"ticker": "MSFT", "name": "Microsoft", "group": "Akcje"},
    "amazon": {"ticker": "AMZN", "name": "Amazon", "group": "Akcje"},
    "nvidia": {"ticker": "NVDA", "name": "Nvidia", "group": "Akcje"},
    "anthropic": {"ticker": "ANT", "name": "Anthropic", "group": "Akcje"},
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


def fetch_yahoo(ticker: str, start: datetime, end: datetime) -> list[dict]:
    params = {"period1": int(start.timestamp()), "period2": int(end.timestamp()), "interval": "1d"}
    last_err = None
    for attempt in range(5):
        try:
            r = requests.get(YAHOO_URL.format(ticker=ticker), params=params, headers=HEADERS, timeout=30)
            if r.status_code == 429:
                raise RuntimeError("429 rate limit")
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            gmtoffset = res.get("meta", {}).get("gmtoffset", 0)
            candles: dict[str, dict] = {}
            for i, t in enumerate(res.get("timestamp") or []):
                c = q["close"][i]
                if c is None:
                    continue
                d = datetime.fromtimestamp(t + gmtoffset, tz=timezone.utc).date().isoformat()
                candles[d] = {"time": d, "open": q["open"][i], "high": q["high"][i], "low": q["low"][i], "close": c}
            return sorted(candles.values(), key=lambda x: x["time"])
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Nie udalo sie pobrac {ticker}: {last_err}")


def fix_levels(levels: list[dict], entry: float | None) -> list[dict]:
    """Poprawka ucietych cyfr z mowy: '760' przy kursie 7600 -> 7600 (x10 / x100 / x1000, jesli wtedy pasuje)."""
    if not entry:
        return levels
    out = []
    for lv in levels:
        p = lv["price"]
        if abs(p / entry - 1) > 0.2:
            for mult in (10, 100, 1000):
                if abs(p * mult / entry - 1) <= 0.15:
                    lv = {**lv, "price": p * mult, "corrected": True}
                    break
        out.append(lv)
    return out


def entry_index(prices: list[dict], published_at: str) -> int | None:
    """Pierwsza sesja zamykajaca sie po publikacji filmu (wejscie po close dnia publikacji)."""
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


def write_json(path: Path, data, pretty: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1) if pretty else json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def build_status(db, cfg: dict, runs: list[dict]) -> dict:
    """Stan danych dla strony: zrodla transkrypcji, kolejka analiz, historia przebiegow, bledy."""
    pv = cfg.get("prompt_version")
    since = (datetime.now(timezone.utc) - timedelta(days=cfg.get("backfill_days", 30))).isoformat()
    src = db.query(
        """SELECT CASE WHEN language_name LIKE 'gemini:%' THEN 'gemini' ELSE 'youtube' END AS source,
                  COUNT(*) AS n, MIN(published_at) AS oldest, MAX(published_at) AS newest, MAX(created_at) AS last_added
           FROM transcripts GROUP BY 1""")
    pending = db.query(
        """SELECT COUNT(*) AS n FROM transcripts t WHERE t.published_at >= ? AND NOT EXISTS (
               SELECT 1 FROM llm_runs r WHERE r.youtube_video_id = t.youtube_video_id AND r.provider = 'gemini'
               AND r.prompt_version = ?)""", [since, pv])[0]["n"]
    try:
        history = db.query("SELECT * FROM pipeline_log ORDER BY id DESC LIMIT 40")
    except Exception:  # noqa: BLE001
        history = []
    failures = db.query(
        "SELECT youtube_video_id, stage, error, attempts, last_attempt_at FROM pipeline_failures ORDER BY last_attempt_at DESC LIMIT 20")
    spent = sum(h["cost_usd"] or 0 for h in history)
    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "promptVersion": pv,
        "backfillDays": cfg.get("backfill_days"),
        "limits": {k: cfg.get(k) for k in ("daily_limit_gemini_transcripts", "daily_limit_analyses",
                                           "max_gemini_transcripts_per_run", "max_analyses_per_run")},
        "models": {"transcribe": cfg.get("gemini_transcribe_model"), "analyze": cfg.get("gemini_model")},
        "sources": src,
        "pendingAnalyses": pending,
        "runs": runs,
        "history": history,
        "failures": failures,
        "recentCostUsd": round(spent, 3),
        "actionsUrl": "https://github.com/lecztomek/yt-invest/actions",
    }


def export(db, cfg: dict, out: Path = OUT_DIR) -> int:
    videos = {
        r["youtube_video_id"]: {
            "id": r["youtube_video_id"], "channel": r["channel_name"], "publishedAt": r["published_at"],
            "url": r["video_url"], "lang": r["language_code"], "title": r["title"],
        }
        for r in db.query(
            "SELECT youtube_video_id, channel_name, title, published_at, video_url, language_code FROM transcripts")
    }
    runs = [
        {"id": f"{r['provider']}:{r['prompt_version']}", "provider": r["provider"], "model": r["model"],
         "promptVersion": r["prompt_version"], "videos": r["n"]}
        for r in db.query(
            """SELECT provider, MAX(provider_model) AS model, prompt_version, COUNT(*) AS n
               FROM llm_runs GROUP BY provider, prompt_version ORDER BY n DESC""")
    ]
    recs = db.query(
        """SELECT youtube_video_id, provider, provider_model, prompt_version, instrument, recommendation, reason,
                  channel_name, published_at, short_term_view, levels_json, statement_type
           FROM llm_recommendations
           WHERE coverage_status = 'mentioned' AND recommendation IS NOT NULL
           ORDER BY published_at""")
    if not recs:
        print("[WARN] Brak rekomendacji w bazie - nic do eksportu")
        return 1

    # Wariant "najnowsza analiza": dla kazdego filmu najnowszy prompt Gemini (np. v10, a dla starszych filmow v2).
    # Dzieki temu nie trzeba ponownie (i platnie) analizowac starych filmow, a strona ma ciagla historie.
    def pv_num(pv: str) -> int:
        digits = "".join(ch for ch in pv if ch.isdigit())
        return int(digits) if digits else 0

    best: dict[str, str] = {}
    for r in recs:
        if r["provider"] != "gemini":
            continue
        cur_best = best.get(r["youtube_video_id"])
        if cur_best is None or pv_num(r["prompt_version"]) > pv_num(cur_best):
            best[r["youtube_video_id"]] = r["prompt_version"]
    latest_recs = [dict(r, provider="gemini", prompt_version="latest") for r in recs
                   if r["provider"] == "gemini" and best.get(r["youtube_video_id"]) == r["prompt_version"]]
    runs.insert(0, {"id": "gemini:latest", "provider": "gemini", "model": "najnowsza analiza dla każdego filmu",
                    "promptVersion": "najnowsza", "videos": len(best)})
    recs = recs + latest_recs
    default_run = "gemini:latest"

    first_pub = min(r["published_at"] for r in recs if r["published_at"])
    start = datetime.fromisoformat(first_pub) - timedelta(days=PRICE_HISTORY_DAYS_BEFORE)
    end = datetime.now(timezone.utc) + timedelta(days=1)

    instruments_meta, all_signals = [], []
    for key, meta in INSTRUMENTS.items():
        slug = key.replace(" ", "_")
        try:
            prices = fetch_yahoo(meta["ticker"], start, end)
        except Exception as e:  # noqa: BLE001
            # nie psujemy strony - zostaw poprzedni plik cen, jesli jest
            print(f"[WARN] {e}", file=sys.stderr)
            old = out / "prices" / f"{slug}.json"
            prices = json.loads(old.read_text(encoding="utf-8")) if old.exists() else []
        print(f"[PRICES] {meta['ticker']}: {len(prices)} sesji")

        signals = []
        for r in (x for x in recs if x["instrument"] == key):
            pub = r["published_at"] or (videos.get(r["youtube_video_id"]) or {}).get("publishedAt")
            idx = entry_index(prices, pub) if prices and pub else None
            entry = prices[idx]["close"] if idx is not None else None
            outcomes = {}
            for h in HORIZONS:
                ret = None
                if idx is not None and idx + h < len(prices):
                    ret = (prices[idx + h]["close"] - entry) / entry
                outcomes[str(h)] = {"ret": round(ret, 5) if ret is not None else None,
                                    "hit": evaluate(r["recommendation"], ret)}
            signals.append({
                "instrument": key, "videoId": r["youtube_video_id"], "provider": r["provider"],
                "model": r["provider_model"], "promptVersion": r["prompt_version"],
                "runId": f"{r['provider']}:{r['prompt_version']}", "rec": r["recommendation"],
                "score": REC_SCORE[r["recommendation"]], "reason": r["reason"], "channel": r["channel_name"],
                "publishedAt": pub, "entryDate": prices[idx]["time"] if idx is not None else None,
                "entryPrice": entry, "outcomes": outcomes,
                "shortTerm": r.get("short_term_view"),
                "levels": fix_levels(json.loads(r["levels_json"]) if r.get("levels_json") else [], entry),
                "statementType": r.get("statement_type"),
                # sygnal do oceny: prognoza/dzialanie (v11+) albo starsze prompty bez rozroznienia
                "evaluable": r.get("statement_type") in (None, "forecast", "action"),
            })
        all_signals.extend(signals)
        write_json(out / "prices" / f"{slug}.json", prices)
        instruments_meta.append({
            "key": key, "slug": slug, "name": meta["name"], "ticker": meta["ticker"], "group": meta["group"],
            "signalCount": len(signals), "lastClose": prices[-1]["close"] if prices else None,
            "lastDate": prices[-1]["time"] if prices else None,
        })

    write_json(out / "meta.json", {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "defaultRunId": default_run,
        "horizons": HORIZONS,
        "passBand": PASS_BAND,
        "runs": runs,
        "instruments": instruments_meta,
        "videos": sorted(videos.values(), key=lambda v: v["publishedAt"] or "", reverse=True),
    }, pretty=True)
    write_json(out / "signals.json", all_signals)
    write_json(out / "status.json", build_status(db, cfg, runs), pretty=True)
    print(f"[DONE] eksport: {len(all_signals)} sygnalow, {len(videos)} filmow, {len(runs)} wariantow -> {out}")
    return 0


if __name__ == "__main__":
    sys.argv[1:1] = ["export"]
    import pipeline

    sys.exit(pipeline.main())
