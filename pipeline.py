#!/usr/bin/env python3
"""Pipeline YT Invest - niezalezne etapy, kazdy zapisuje wynik do bazy od razu po wykonaniu.

    python pipeline.py transcripts   # 1. nowe filmy z kanalow -> surowe transkrypcje (wymaga IP domowego)
    python pipeline.py analyze       # 2. transkrypcje bez analizy -> Gemini -> rekomendacje
    python pipeline.py export        # 3. baza + ceny -> JSON-y strony (web/public/data)
    python pipeline.py backup PLIK   # zrzut calej bazy do PLIK.json.gz (restore PLIK - odtworzenie)
    python pipeline.py migrate-sqlite transcripts.db   # jednorazowo: stara baza SQLite -> obecna baza

Baza: Cloudflare D1 (CF_API_TOKEN, CF_ACCOUNT_ID, CF_D1_DATABASE_ID) albo lokalnie DB_PATH=plik.db - patrz db.py.
Inne sekrety:
    GEMINI_API_KEYS - klucz(e) Gemini oddzielone przecinkami (etap analyze)
    YT_PROXY_URL    - opcjonalny proxy dla YouTube (http://user:pass@host:port)
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import db as dbmod

ROOT = Path(__file__).resolve().parent
RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
RSS_MAX = 15
ATOM = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
BLOCK_MARKERS = (
    "not a bot", "google.com/sorry", "/sorry/", "requestblocked", "ipblocked",
    "blocking requests from your ip", "too many requests", "429",
)


def log(msg: str) -> None:
    print(msg, flush=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_config(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ======================================================================= YouTube

def ydl_opts(extra: dict | None = None) -> dict:
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    if os.environ.get("YT_PROXY_URL"):
        opts["proxy"] = os.environ["YT_PROXY_URL"]
    if extra:
        opts.update(extra)
    return opts


def resolve_channel_id(channel: dict) -> str:
    if channel.get("channel_id"):
        return channel["channel_id"]
    import yt_dlp

    with yt_dlp.YoutubeDL(ydl_opts({"extract_flat": True, "playlistend": 1})) as ydl:
        info = ydl.extract_info(channel["url"].rstrip("/") + "/videos", download=False)
    log(f"  [INFO] channel_id={info['channel_id']} - dopisz do config.json, zeby pominac ten krok")
    return info["channel_id"]


def list_rss_videos(channel: dict, limit: int) -> list[dict]:
    """Najnowsze filmy z RSS (max 15): bez blokad anty-botowych, z dokladna data publikacji."""
    r = requests.get(RSS_URL.format(resolve_channel_id(channel)), timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    channel_name = root.findtext("a:title", namespaces=ATOM)
    out = []
    for e in root.findall("a:entry", ATOM)[:limit]:
        published = e.findtext("a:published", namespaces=ATOM)
        link = e.find("a:link", ATOM)
        out.append({
            "id": e.findtext("yt:videoId", namespaces=ATOM),
            "title": e.findtext("a:title", namespaces=ATOM),
            "channel_name": e.findtext("a:author/a:name", namespaces=ATOM) or channel_name,
            "published_at": datetime.fromisoformat(published).astimezone(timezone.utc).isoformat() if published else None,
            "is_short": link is not None and "/shorts/" in link.get("href", ""),
        })
    return out


def list_channel_videos(channel: dict, limit: int) -> list[dict]:
    """`limit` najnowszych filmow, od najnowszego wstecz. >15 -> lista kanalu z yt-dlp."""
    rss = list_rss_videos(channel, min(limit, RSS_MAX))
    if limit <= RSS_MAX:
        return rss
    import yt_dlp

    by_id = {v["id"]: v for v in rss}
    url = channel.get("url") or f"https://www.youtube.com/channel/{resolve_channel_id(channel)}"
    with yt_dlp.YoutubeDL(ydl_opts({"extract_flat": True, "playlistend": limit})) as ydl:
        info = ydl.extract_info(url.rstrip("/") + "/videos", download=False)
    out = []
    for e in (info.get("entries") or [])[:limit]:
        vid = e.get("id")
        if not vid:
            continue
        if vid in by_id:
            out.append(by_id[vid])
            continue
        ts = e.get("timestamp") or e.get("release_timestamp")
        out.append({
            "id": vid,
            "title": e.get("title"),
            "channel_name": info.get("channel") or info.get("uploader") or "unknown",
            "published_at": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None,
            "is_short": False,
        })
    return out


YT_API = "https://www.googleapis.com/youtube/v3"


def iso_duration_seconds(d: str) -> int:
    import re
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    days, h, mi, s = (int(x or 0) for x in m.groups())
    return days * 86400 + h * 3600 + mi * 60 + s


def list_videos_data_api(channel: dict, since: datetime, api_key: str, max_pages: int = 10) -> list[dict]:
    """Oficjalne YouTube Data API: filmy kanalu od `since`, z dokladna data i dlugoscia (bez blokad)."""
    uploads = "UU" + resolve_channel_id(channel)[2:]
    ids, token = [], None
    for _ in range(max_pages):
        params = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50, "key": api_key}
        if token:
            params["pageToken"] = token
        r = requests.get(f"{YT_API}/playlistItems", params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        page = data.get("items", [])
        ids += [it["contentDetails"]["videoId"] for it in page]
        oldest = min((it["contentDetails"].get("videoPublishedAt") or "9999" for it in page), default="9999")
        token = data.get("nextPageToken")
        if not token or oldest < since.isoformat():
            break
    out = []
    for i in range(0, len(ids), 50):
        r = requests.get(f"{YT_API}/videos", timeout=30, params={
            "part": "snippet,contentDetails", "id": ",".join(ids[i:i + 50]), "key": api_key})
        r.raise_for_status()
        for v in r.json().get("items", []):
            sn = v["snippet"]
            published = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
            if published < since:
                continue
            out.append({
                "id": v["id"],
                "title": sn.get("title"),
                "channel_name": sn.get("channelTitle"),
                "published_at": published.isoformat(),
                "is_short": iso_duration_seconds(v["contentDetails"].get("duration", "")) <= 180,
                "is_live": sn.get("liveBroadcastContent", "none") != "none",
            })
    return sorted(out, key=lambda v: v["published_at"], reverse=True)


def list_recent_videos(channel: dict, days: int) -> list[dict]:
    """Filmy z ostatnich `days` dni: YouTube Data API (YT_DATA_API_KEY) albo RSS (max 15 najnowszych)."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    key = os.environ.get("YT_DATA_API_KEY")
    if key:
        return list_videos_data_api(channel, since, key)
    log("  [INFO] Brak YT_DATA_API_KEY - lista z RSS (tylko 15 najnowszych filmow)")
    return [v for v in list_rss_videos(channel, RSS_MAX)
            if v["published_at"] and datetime.fromisoformat(v["published_at"]) >= since]


def fill_published_at(video: dict) -> None:
    if video.get("published_at"):
        return
    import yt_dlp

    with yt_dlp.YoutubeDL(ydl_opts()) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video['id']}", download=False)
    ts = info.get("release_timestamp") or info.get("timestamp")
    if ts:
        video["published_at"] = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    elif info.get("upload_date"):
        video["published_at"] = datetime.strptime(info["upload_date"], "%Y%m%d").replace(tzinfo=timezone.utc).isoformat()
    if info.get("channel"):
        video["channel_name"] = info["channel"]


def fetch_transcript(video_id: str, languages: list[str]) -> dict:
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api.proxies import GenericProxyConfig

    proxy = os.environ.get("YT_PROXY_URL")
    api = YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None)
    t = api.fetch(video_id, languages=languages)
    text = " ".join(c.text.strip() for c in t if c.text and c.text.strip())
    if not text:
        raise RuntimeError("pusta transkrypcja")
    return {"text": text, "language_code": t.language_code, "language_name": t.language, "is_generated": int(bool(t.is_generated))}


def is_youtube_block(e: Exception) -> bool:
    msg = f"{type(e).__name__} {e}".lower()
    return any(m in msg for m in BLOCK_MARKERS)


# ======================================================================= failures

def run_url() -> str | None:
    if os.environ.get("GITHUB_RUN_ID"):
        return f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    return None


def log_stage(db: dbmod.BaseDB, stage: str, ok: int, failed: int = 0, pending: int | None = None,
              cost: float | None = None, note: str | None = None) -> None:
    """Wpis do historii przebiegow (pokazywanej na stronie "Stan danych"). Bledy zapisu nie przerywaja etapu."""
    try:
        db.insert_many("pipeline_log", ["stage", "finished_at", "ok", "failed", "pending", "cost_usd", "note", "run_url"],
                       [[stage, now_iso(), ok, failed, pending, round(cost, 4) if cost is not None else None, note, run_url()]],
                       on_conflict="ABORT")
    except Exception as e:  # noqa: BLE001
        log(f"[WARN] nie zapisano historii przebiegu: {e}")


def record_failure(db: dbmod.BaseDB, video_id: str, stage: str, error: str) -> None:
    db.execute(
        """INSERT INTO pipeline_failures (youtube_video_id, stage, error, attempts, last_attempt_at)
           VALUES (?, ?, ?, 1, ?)
           ON CONFLICT(youtube_video_id) DO UPDATE SET stage = excluded.stage, error = excluded.error,
             attempts = pipeline_failures.attempts + 1, last_attempt_at = excluded.last_attempt_at""",
        [video_id, stage, error[:1000], now_iso()],
    )


def failure_counts(db: dbmod.BaseDB, stage: str) -> dict[str, int]:
    return {r["youtube_video_id"]: r["attempts"] for r in db.query(
        "SELECT youtube_video_id, attempts FROM pipeline_failures WHERE stage = ?", [stage])}


def clear_failure(db: dbmod.BaseDB, video_id: str) -> None:
    db.execute("DELETE FROM pipeline_failures WHERE youtube_video_id = ?", [video_id])


# ======================================================================= etap 1: transkrypcje

def cmd_transcripts(args, cfg: dict, db: dbmod.BaseDB) -> int:
    limit = args.limit or cfg.get("videos_per_channel", 15)
    max_new = args.max_new if args.max_new is not None else cfg.get("max_transcripts_per_run", 8)
    pause = cfg.get("pause_between_transcripts_sec", [40, 90])
    languages = cfg.get("transcript_languages", ["pl", "en"])

    have = {r["youtube_video_id"] for r in db.query("SELECT youtube_video_id FROM transcripts")}
    fails = failure_counts(db, "transcript")
    saved = failed = 0
    blocked = False

    for channel in cfg["channels"]:
        if blocked or saved >= max_new:
            break
        log(f"[CHANNEL] {channel.get('url') or channel.get('channel_id')}")
        try:
            videos = list_channel_videos(channel, limit)
        except Exception as e:  # noqa: BLE001
            log(f"  [ERROR] lista filmow: {str(e)[:300]}")
            failed += 1
            continue
        todo = [v for v in videos if not v["is_short"] and v["id"] not in have and fails.get(v["id"], 0) < args.max_attempts]
        log(f"  {len(videos)} filmow na liscie, {len(todo)} bez transkrypcji")

        for v in todo:
            if saved >= max_new:
                log(f"  [LIMIT] {max_new} transkrypcji na przebieg - reszta w nastepnym")
                break
            if saved:
                time.sleep(random.uniform(*pause))  # nie drazniac YouTube
            log(f"  [VIDEO] {v['id']} {v['title'] or ''}")
            try:
                fill_published_at(v)
                tr = fetch_transcript(v["id"], languages)
            except Exception as e:  # noqa: BLE001
                if is_youtube_block(e):
                    log("  [BLOCKED] YouTube blokuje pobieranie z tego IP - koncze, sprobuje w nastepnym przebiegu.")
                    blocked = True
                    break
                log(f"  [ERROR] {str(e)[:300]}")
                record_failure(db, v["id"], "transcript", str(e))
                failed += 1
                continue
            # zapis od razu - kolejne etapy nie musza czekac na koniec przebiegu
            db.insert_many(
                "transcripts",
                ["youtube_video_id", "channel_name", "title", "published_at", "transcript_text", "language_code",
                 "language_name", "is_generated", "video_url", "created_at"],
                [[v["id"], v["channel_name"], v["title"], v["published_at"], tr["text"], tr["language_code"],
                  tr["language_name"], tr["is_generated"], f"https://www.youtube.com/watch?v={v['id']}", now_iso()]],
            )
            clear_failure(db, v["id"])
            have.add(v["id"])
            saved += 1
            log(f"  [SAVED] {v['id']} ({tr['language_code']}, {len(tr['text'])} znakow, {v['published_at']})")

    log(f"[DONE] transkrypcje: zapisano={saved}, bledy={failed}, blokada={blocked}")
    log_stage(db, "transcripts-youtube", saved, failed,
              note="YouTube blokuje IP komputera" if blocked else None)
    return 3 if blocked and not saved else 0


# ======================================================================= etap 1b: transkrypcja przez Gemini

def cmd_transcripts_gemini(args, cfg: dict, db: dbmod.BaseDB) -> int:
    """Transkrypcje przez Gemini z linku YouTube - bez pobierania czegokolwiek z naszego IP.
    Bierze filmy z ostatnich `backfill_days` dni, ktore nie maja transkrypcji co najmniej
    `gemini_transcript_after_hours` godzin po publikacji (wczesniej dajemy szanse darmowym napisom)."""
    import llm

    keys = [k.strip() for k in os.environ.get("GEMINI_API_KEYS", "").split(",") if k.strip()]
    if not keys:
        log("[ERROR] Brak GEMINI_API_KEYS")
        return 2
    days = args.days or cfg.get("backfill_days", 30)
    after_h = cfg.get("gemini_transcript_after_hours", 6)
    max_new = args.max if args.max is not None else cfg.get("max_gemini_transcripts_per_run", 1)
    model = cfg.get("gemini_transcribe_model", cfg["gemini_model"])
    # limit dzienny (UTC) - zeby automat nie przepalil kredytu
    today = datetime.now(timezone.utc).date().isoformat()
    used = db.query("SELECT COUNT(*) AS n FROM transcripts WHERE language_name LIKE 'gemini:%' AND created_at >= ?",
                    [today])[0]["n"]
    daily = cfg.get("daily_limit_gemini_transcripts", 4)
    if args.max is None:
        max_new = min(max_new, max(0, daily - used))
    log(f"[BUDGET] transkrypcje Gemini dzis: {used}/{daily}")
    if max_new <= 0:
        log("[DONE] dzienny limit transkrypcji Gemini wykorzystany")
        return 0
    have = {r["youtube_video_id"] for r in db.query("SELECT youtube_video_id FROM transcripts")}
    fails = failure_counts(db, "transcript-gemini")
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=after_h)).isoformat()

    todo = []
    for channel in cfg["channels"]:
        try:
            vids = list_recent_videos(channel, days)
        except Exception as e:  # noqa: BLE001
            log(f"  [ERROR] lista filmow: {str(e)[:300]}")
            continue
        todo += [v for v in vids if v["id"] not in have and not v["is_short"] and not v.get("is_live")
                 and v["published_at"] and v["published_at"] <= cutoff and fails.get(v["id"], 0) < 3]
    todo.sort(key=lambda v: v["published_at"], reverse=True)
    log(f"[TRANSCRIBE] {len(todo)} filmow z ostatnich {days} dni bez transkrypcji; w tym przebiegu {min(len(todo), max_new)} ({model})")

    done, cost = 0, 0.0
    for v in todo[:max_new]:
        url = f"https://www.youtube.com/watch?v={v['id']}"
        try:
            text, c = llm.transcribe_youtube(api_keys=keys, model=model, video_url=url)
        except (llm.QuotaExhausted, llm.GeminiUnavailable) as e:
            log(f"  [STOP] {type(e).__name__}: {str(e)[:200]}")
            break
        except Exception as e:  # noqa: BLE001
            log(f"  [ERROR] {v['id']}: {str(e)[:300]}")
            record_failure(db, v["id"], "transcript-gemini", str(e))
            continue
        db.insert_many(
            "transcripts",
            ["youtube_video_id", "channel_name", "title", "published_at", "transcript_text", "language_code",
             "language_name", "is_generated", "video_url", "created_at"],
            [[v["id"], v["channel_name"], v["title"], v["published_at"], text, "en", f"gemini:{model}", 1, url, now_iso()]],
        )
        clear_failure(db, v["id"])
        done += 1
        cost += c
        log(f"  [SAVED] {v['id']} {v['published_at'][:10]} {len(text)} znakow, ~${c:.3f} | {v['title']}")

    log(f"[DONE] transkrypcje Gemini: zapisano={done}, koszt ~${cost:.2f}")
    if todo[:max_new]:
        log_stage(db, "transcripts-gemini", done, len(todo[:max_new]) - done, pending=len(todo) - done, cost=cost)
    return 0


# ======================================================================= etap 2: analiza

def instruments_from_config(cfg: dict) -> list[dict]:
    return [i if isinstance(i, dict) else {"key": i} for i in cfg["instruments"]]


def cmd_analyze(args, cfg: dict, db: dbmod.BaseDB) -> int:
    import llm

    keys = [k.strip() for k in os.environ.get("GEMINI_API_KEYS", os.environ.get("GEMINI_API_KEY", "")).split(",") if k.strip()]
    if not keys:
        log("[ERROR] Brak GEMINI_API_KEYS")
        return 2
    provider, model, prompt_version = "gemini", cfg["gemini_model"], cfg["prompt_version"]
    system_prompt = (ROOT / cfg["system_prompt_path"]).read_text(encoding="utf-8").strip()
    instruments = instruments_from_config(cfg)
    inst_keys = [i["key"].strip().lower() for i in instruments]
    fails = failure_counts(db, "analysis")

    todo = db.query(
        """SELECT t.youtube_video_id, t.channel_name, t.published_at, t.title FROM transcripts t
           WHERE NOT EXISTS (SELECT 1 FROM llm_runs r WHERE r.youtube_video_id = t.youtube_video_id
                             AND r.provider = ? AND r.prompt_version = ?)
           ORDER BY t.published_at DESC""",
        [provider, prompt_version],
    )
    max_runs = args.max if args.max is not None else cfg.get("max_analyses_per_run", 2)
    today = datetime.now(timezone.utc).date().isoformat()
    used = db.query("SELECT COUNT(*) AS n FROM llm_runs WHERE provider = ? AND created_at >= ?", [provider, today])[0]["n"]
    daily = cfg.get("daily_limit_analyses", 6)
    if args.max is None:
        max_runs = min(max_runs, max(0, daily - used))
    log(f"[BUDGET] analizy dzis: {used}/{daily}")
    pending = [t for t in todo if fails.get(t["youtube_video_id"], 0) < args.max_attempts]
    if not cfg.get("reanalyze_old", False):
        # oszczednie: nowym promptem tylko filmy z okna backfill_days; starsze zostaja z poprzednia analiza
        since = (datetime.now(timezone.utc) - timedelta(days=cfg.get("backfill_days", 30))).isoformat()
        pending = [t for t in pending if (t["published_at"] or "") >= since]
    todo = pending[:max_runs]
    log(f"[ANALYZE] {len(pending)} filmow czeka na analize, w tym przebiegu {len(todo)} ({model}, {prompt_version})")
    done = failed = 0
    total_cost = 0.0

    for t in todo:
        vid = t["youtube_video_id"]
        try:
            text = db.query("SELECT transcript_text FROM transcripts WHERE youtube_video_id = ?", [vid])[0]["transcript_text"]
            prompt = llm.build_user_prompt(video_id=vid, channel=t["channel_name"], published_at=t["published_at"],
                                           title=t.get("title"), instruments=instruments, transcript=text)
            batch = llm.call_gemini(api_keys=keys, model=model, system_prompt=system_prompt, user_prompt=prompt,
                                    thinking_budget=cfg.get("analysis_thinking_budget"))
            cost = getattr(batch, "_cost", 0.0)
            total_cost += cost
            items = llm.normalize(batch, inst_keys)
            save_analysis(db, vid, t["channel_name"], t["published_at"], provider, model, prompt_version, items)
            clear_failure(db, vid)
            done += 1
            calls = [f"{i['instrument']}={i['recommendation']}" for i in items if i["coverage_status"] == "mentioned"]
            log(f"  [OK] {vid} {(t['published_at'] or '')[:10]} ~${cost:.3f}: {', '.join(calls) or 'brak instrumentow'}")
        except llm.QuotaExhausted as e:
            log(f"  [QUOTA] Limit Gemini wyczerpany - koncze, reszta w nastepnym przebiegu. ({str(e)[:200]})")
            break
        except llm.GeminiUnavailable as e:
            log(f"  [UNAVAILABLE] Gemini chwilowo niedostepny - koncze, sprobuje w nastepnym przebiegu. ({str(e)[:200]})")
            break
        except Exception as e:  # noqa: BLE001
            log(f"  [ERROR] {vid}: {str(e)[:300]}")
            record_failure(db, vid, "analysis", str(e))
            failed += 1

    log(f"[DONE] analiza: ok={done}, bledy={failed}, zostalo={len(pending) - done}")
    if todo or failed:
        log_stage(db, "analyze", done, failed, pending=len(pending) - done, cost=total_cost)
    return 1 if failed and not done else 0


def save_analysis(db, vid, channel, published_at, provider, model, prompt_version, items: list[dict], created_at=None):
    created_at = created_at or now_iso()
    # najpierw rekomendacje, na koncu llm_runs = znacznik "analiza kompletna"
    db.execute("DELETE FROM llm_recommendations WHERE youtube_video_id = ? AND provider = ? AND prompt_version = ?",
               [vid, provider, prompt_version])
    db.insert_many(
        "llm_recommendations",
        ["youtube_video_id", "provider", "provider_model", "prompt_version", "instrument", "coverage_status",
         "recommendation", "reason", "channel_name", "published_at", "created_at", "short_term_view", "levels_json",
         "statement_type"],
        [[vid, provider, model, prompt_version, i["instrument"], i["coverage_status"], i.get("recommendation"),
          i["reason"], channel, published_at, created_at, i.get("short_term_view"),
          json.dumps(i["levels"]) if i.get("levels") else None, i.get("statement_type")] for i in items],
    )
    db.insert_many(
        "llm_runs",
        ["youtube_video_id", "provider", "provider_model", "prompt_version", "raw_json", "created_at"],
        [[vid, provider, model, prompt_version, json.dumps({"items": items}, ensure_ascii=False), created_at]],
    )


# ======================================================================= backup / migracja

def cmd_backup(args, cfg: dict, db: dbmod.BaseDB) -> int:
    out = {"createdAt": now_iso(), "tables": {}}
    for table in dbmod.TABLES:
        rows, offset = [], 0
        while True:
            chunk = db.query(f"SELECT * FROM {table} ORDER BY rowid LIMIT 200 OFFSET ?", [offset])
            rows += chunk
            offset += len(chunk)
            if len(chunk) < 200:
                break
        out["tables"][table] = rows
        log(f"[BACKUP] {table}: {len(rows)} wierszy")
    with gzip.open(args.path, "wt", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    log(f"[DONE] {args.path} ({Path(args.path).stat().st_size // 1024} KB)")
    return 0


def cmd_restore(args, cfg: dict, db: dbmod.BaseDB) -> int:
    with gzip.open(args.path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    for table, rows in data["tables"].items():
        for r in rows:  # pojedynczo - transkrypcje sa duze
            db.insert_many(table, list(r.keys()), [list(r.values())])
        log(f"[RESTORE] {table}: {len(rows)} wierszy")
    return 0


def cmd_migrate_sqlite(args, cfg: dict, db: dbmod.BaseDB) -> int:
    """Przenosi dane ze starej bazy (transcripts.db) do obecnej bazy (D1)."""
    src = sqlite3.connect(args.path)
    src.row_factory = sqlite3.Row
    cols = {r[1] for r in src.execute("PRAGMA table_info(transcripts)")}
    title = "title" if "title" in cols else "NULL AS title"
    rows = src.execute(
        f"""SELECT youtube_video_id, channel_name, {title}, published_at, transcript_text, language_code,
                   language_name, is_generated, video_url, created_at FROM transcripts"""
    ).fetchall()
    for r in rows:  # pojedynczo - transkrypcje sa duze
        db.insert_many("transcripts", list(r.keys()), [list(r)])
    log(f"[MIGRATE] transcripts: {len(rows)}")

    runs = src.execute(
        """SELECT youtube_video_id, provider, MAX(provider_model) AS model, prompt_version,
                  MAX(channel_name) AS channel_name, MAX(published_at) AS published_at, MIN(created_at) AS created_at
           FROM llm_recommendations GROUP BY youtube_video_id, provider, prompt_version"""
    ).fetchall()
    for run in runs:
        items = [dict(i) for i in src.execute(
            """SELECT instrument, coverage_status, recommendation, reason FROM llm_recommendations
               WHERE youtube_video_id = ? AND provider = ? AND prompt_version = ? ORDER BY rowid""",
            (run["youtube_video_id"], run["provider"], run["prompt_version"]))]
        save_analysis(db, run["youtube_video_id"], run["channel_name"], run["published_at"], run["provider"],
                      run["model"], run["prompt_version"], items, created_at=run["created_at"])
    log(f"[MIGRATE] analizy: {len(runs)}")
    return 0


# ======================================================================= main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("transcripts", help="Etap 1: pobierz nowe transkrypcje")
    p.add_argument("--limit", type=int, help="Ile najnowszych filmow na kanal sprawdzic (od najnowszego wstecz)")
    p.add_argument("--max-new", type=int, help="Maks. nowych transkrypcji w tym przebiegu")
    p.add_argument("--max-attempts", type=int, default=5)

    p = sub.add_parser("analyze", help="Etap 2: przeanalizuj transkrypcje bez analizy")
    p.add_argument("--max", type=int, help="Maks. filmow w tym przebiegu (domyslnie max_analyses_per_run z configu)")
    p.add_argument("--max-attempts", type=int, default=5)

    p = sub.add_parser("transcripts-gemini", help="Etap 1b: transkrypcje przez Gemini z linku YouTube")
    p.add_argument("--days", type=int, help="Okno wstecz w dniach (domyslnie backfill_days z configu)")
    p.add_argument("--max", type=int, help="Maks. transkrypcji w tym przebiegu")

    sub.add_parser("export", help="Etap 3: wygeneruj dane strony")

    p = sub.add_parser("backup", help="Zrzut bazy do pliku .json.gz")
    p.add_argument("path")
    p = sub.add_parser("restore", help="Wczytaj zrzut .json.gz do bazy")
    p.add_argument("path")
    p = sub.add_parser("migrate-sqlite", help="Jednorazowo: stara baza SQLite -> obecna baza")
    p.add_argument("path")

    args = ap.parse_args()
    cfg = load_config(args.config)
    db = dbmod.connect()
    db.init_schema()
    log(f"[DB] {db!r}")

    if args.cmd == "export":
        import export_site_data
        return export_site_data.export(db, cfg)
    return {
        "transcripts": cmd_transcripts,
        "transcripts-gemini": cmd_transcripts_gemini,
        "analyze": cmd_analyze,
        "backup": cmd_backup,
        "restore": cmd_restore,
        "migrate-sqlite": cmd_migrate_sqlite,
    }[args.cmd](args, cfg, db)


if __name__ == "__main__":
    sys.exit(main())
