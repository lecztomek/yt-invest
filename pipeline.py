#!/usr/bin/env python3
"""Pelny pipeline: nowe filmy z kanalow -> transkrypcje -> analiza Gemini -> (opcjonalnie) eksport danych strony.

Konfiguracja (bez sekretow) w config.json. Sekrety przez zmienne srodowiskowe:
    GEMINI_API_KEYS   - jeden lub kilka kluczy Gemini oddzielonych przecinkami (wymagane do analizy)
    YT_PROXY_URL      - opcjonalny proxy http(s)://user:pass@host:port dla YouTube
                        (YouTube czesto blokuje IP serwerow GitHub Actions)
    YT_COOKIES        - opcjonalna zawartosc pliku cookies.txt (format Netscape) dla yt-dlp

Uzycie:
    python pipeline.py                      # wszystkie kanaly z configu
    python pipeline.py --limit 3 --export   # 3 najnowsze filmy na kanal + eksport JSON dla strony
    python pipeline.py --skip-analysis      # tylko transkrypcje
"""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests
import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api.proxies import GenericProxyConfig

import analyze_video_gemini as gem
from save_transcript import init_db as init_transcripts_db

ROOT = Path(__file__).resolve().parent


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- YouTube

def ydl_opts(extra: dict | None = None) -> dict:
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    proxy = os.environ.get("YT_PROXY_URL")
    if proxy:
        opts["proxy"] = proxy
    cookies = os.environ.get("YT_COOKIES")
    if cookies:
        f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        f.write(cookies)
        f.close()
        opts["cookiefile"] = f.name
    if extra:
        opts.update(extra)
    return opts


RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
ATOM = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def resolve_channel_id(channel: dict) -> str:
    if channel.get("channel_id"):
        return channel["channel_id"]
    with yt_dlp.YoutubeDL(ydl_opts({"extract_flat": True, "playlistend": 1})) as ydl:
        info = ydl.extract_info(channel["url"].rstrip("/") + "/videos", download=False)
    log(f"  [INFO] channel_id={info['channel_id']} - dopisz do config.json, zeby pominac ten krok")
    return info["channel_id"]


RSS_MAX = 15


def list_rss_videos(channel: dict, limit: int) -> list[dict]:
    """Najnowsze filmy z RSS kanalu (max 15) - bez blokad anty-botowych i z dokladna data publikacji."""
    channel_id = resolve_channel_id(channel)
    r = requests.get(RSS_URL.format(channel_id), timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    channel_name = root.findtext("a:title", namespaces=ATOM)
    videos = []
    for e in root.findall("a:entry", ATOM)[:limit]:
        published = e.findtext("a:published", namespaces=ATOM)
        link = e.find("a:link", ATOM)
        videos.append({
            "id": e.findtext("yt:videoId", namespaces=ATOM),
            "title": e.findtext("a:title", namespaces=ATOM),
            "channel_name": e.findtext("a:author/a:name", namespaces=ATOM) or channel_name,
            "published_at": datetime.fromisoformat(published).astimezone(timezone.utc).isoformat() if published else None,
            "is_short": link is not None and "/shorts/" in link.get("href", ""),
        })
    return videos


def list_channel_videos(channel: dict, limit: int) -> list[dict]:
    """Najnowsze `limit` filmow, od najnowszego wstecz. Do 15 - RSS; glebiej - lista kanalu z yt-dlp
    (daty publikacji starszych filmow dociagane przy zapisie transkrypcji)."""
    rss = list_rss_videos(channel, min(limit, RSS_MAX))
    if limit <= RSS_MAX:
        return rss
    by_id = {v["id"]: v for v in rss}
    url = channel.get("url") or f"https://www.youtube.com/channel/{resolve_channel_id(channel)}"
    with yt_dlp.YoutubeDL(ydl_opts({"extract_flat": True, "playlistend": limit})) as ydl:
        info = ydl.extract_info(url.rstrip("/") + "/videos", download=False)
    videos = []
    for e in (info.get("entries") or [])[:limit]:
        vid = e.get("id")
        if not vid:
            continue
        if vid in by_id:
            videos.append(by_id[vid])
            continue
        ts = e.get("timestamp") or e.get("release_timestamp")
        videos.append({
            "id": vid,
            "title": e.get("title"),
            "channel_name": info.get("channel") or info.get("uploader") or "unknown",
            "published_at": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None,
            "is_short": False,  # zakladka /videos nie zawiera shortsow
        })
    return videos


def fill_published_at(video: dict) -> None:
    """Data publikacji dla starszych filmow (spoza RSS) - z metadanych yt-dlp."""
    if video.get("published_at"):
        return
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
    proxy = os.environ.get("YT_PROXY_URL")
    api = YouTubeTranscriptApi(
        proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None
    )
    t = api.fetch(video_id, languages=languages)
    text = " ".join(c.text.strip() for c in t if c.text and c.text.strip())
    return {
        "transcript_text": text,
        "language_code": t.language_code,
        "language_name": t.language,
        "is_generated": int(bool(t.is_generated)),
    }


# ---------------------------------------------------------------- DB

def ensure_schema(conn: sqlite3.Connection) -> None:
    init_transcripts_db(conn)
    gem.init_db(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(transcripts)")}
    if "title" not in cols:
        conn.execute("ALTER TABLE transcripts ADD COLUMN title TEXT")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS pipeline_failures (
               youtube_video_id TEXT PRIMARY KEY,
               stage TEXT NOT NULL,
               error TEXT NOT NULL,
               attempts INTEGER NOT NULL DEFAULT 1,
               last_attempt_at TEXT NOT NULL
           )"""
    )
    conn.commit()


BLOCK_MARKERS = (
    "not a bot", "google.com/sorry", "/sorry/", "requestblocked", "ipblocked",
    "blocking requests from your ip", "too many requests", "429",
)


def is_youtube_block(e: Exception) -> bool:
    msg = f"{type(e).__name__} {e}".lower()
    return any(m in msg for m in BLOCK_MARKERS)


def record_failure(conn: sqlite3.Connection, video_id: str, stage: str, error: str) -> None:
    conn.execute(
        """INSERT INTO pipeline_failures (youtube_video_id, stage, error, attempts, last_attempt_at)
           VALUES (?, ?, ?, 1, ?)
           ON CONFLICT(youtube_video_id) DO UPDATE SET
             stage = excluded.stage, error = excluded.error,
             attempts = attempts + 1, last_attempt_at = excluded.last_attempt_at""",
        (video_id, stage, error[:1000], datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def failure_attempts(conn: sqlite3.Connection, video_id: str) -> int:
    r = conn.execute("SELECT attempts FROM pipeline_failures WHERE youtube_video_id = ?", (video_id,)).fetchone()
    return r[0] if r else 0


def clear_failure(conn: sqlite3.Connection, video_id: str) -> None:
    conn.execute("DELETE FROM pipeline_failures WHERE youtube_video_id = ?", (video_id,))
    conn.commit()


# ---------------------------------------------------------------- steps

def save_new_transcript(conn: sqlite3.Connection, video: dict, languages: list[str]) -> bool:
    video_id = video["id"]
    if conn.execute("SELECT 1 FROM transcripts WHERE youtube_video_id = ?", (video_id,)).fetchone():
        return True
    fill_published_at(video)
    tr = fetch_transcript(video_id, languages)
    if not tr["transcript_text"]:
        raise RuntimeError("pusta transkrypcja")
    conn.execute(
        """INSERT INTO transcripts (youtube_video_id, channel_name, published_at, transcript_text, language_code,
                                    language_name, is_generated, video_url, created_at, title)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            video_id, video["channel_name"], video["published_at"], tr["transcript_text"], tr["language_code"],
            tr["language_name"], tr["is_generated"], f"https://www.youtube.com/watch?v={video_id}",
            datetime.now(timezone.utc).isoformat(), video["title"],
        ),
    )
    conn.commit()
    log(f"  [OK] transkrypcja {video_id} ({tr['language_code']}, {len(tr['transcript_text'])} znakow)")
    return True


def analyze(conn: sqlite3.Connection, cfg: dict, api_keys: list[str], video_id: str) -> None:
    conn.row_factory = sqlite3.Row
    row = gem.get_transcript_row(conn, video_id)
    conn.row_factory = None
    gem.run_gemini(
        conn=conn,
        gemini_cfg={"model": cfg["gemini_model"], "api_keys": api_keys},
        prompt_version=cfg["prompt_version"],
        system_prompt=gem.load_text(str(ROOT / cfg["system_prompt_path"])),
        instruments=[x.strip().lower() for x in cfg["instruments"]],
        transcript_row=row,
    )


def backfill_titles(conn: sqlite3.Connection, titles: dict[str, str]) -> None:
    for vid, title in titles.items():
        if title:
            conn.execute("UPDATE transcripts SET title = ? WHERE youtube_video_id = ? AND title IS NULL", (title, vid))
    conn.commit()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--db", default=str(ROOT / "transcripts.db"))
    ap.add_argument("--limit", type=int, help="Ile najnowszych filmow na kanal, od najnowszego wstecz (nadpisuje config; >15 = lista kanalu przez yt-dlp)")
    ap.add_argument("--max-attempts", type=int, default=5, help="Po tylu nieudanych probach film jest pomijany")
    ap.add_argument("--skip-analysis", action="store_true")
    ap.add_argument("--export", action="store_true", help="Na koncu uruchom export_site_data.py")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    limit = args.limit or cfg.get("videos_per_channel", 10)
    api_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEYS", os.environ.get("GEMINI_API_KEY", "")).split(",") if k.strip()]
    if not api_keys and not args.skip_analysis:
        log("[ERROR] Brak GEMINI_API_KEYS w srodowisku (albo uzyj --skip-analysis).")
        return 2

    conn = sqlite3.connect(args.db)
    ensure_schema(conn)
    expected = len(cfg["instruments"])
    stats = {"new_transcripts": 0, "analyzed": 0, "failed": 0}

    for channel in cfg["channels"]:
        log(f"[CHANNEL] {channel.get('url') or channel.get('channel_id')}")
        try:
            videos = list_channel_videos(channel, limit)
        except Exception as e:  # noqa: BLE001
            log(f"  [ERROR] nie udalo sie pobrac listy filmow: {str(e)[:300]}")
            stats["failed"] += 1
            continue
        backfill_titles(conn, {v["id"]: v["title"] for v in videos})
        if stats.get("blocked"):
            continue

        for v in videos:
            vid = v["id"]
            if v["is_short"]:
                continue
            if gem.get_existing_count(conn, vid, "gemini", cfg["prompt_version"]) == expected:
                continue  # juz gotowe
            if failure_attempts(conn, vid) >= args.max_attempts:
                log(f"  [SKIP] {vid} - przekroczono limit prob ({args.max_attempts})")
                continue
            log(f"  [VIDEO] {vid} {v['title'] or ''}")
            stage = "transcript"
            try:
                had = conn.execute("SELECT 1 FROM transcripts WHERE youtube_video_id = ?", (vid,)).fetchone()
                if not save_new_transcript(conn, v, cfg.get("transcript_languages", ["pl", "en"])):
                    continue
                if not had:
                    stats["new_transcripts"] += 1
                if not args.skip_analysis:
                    stage = "analysis"
                    analyze(conn, cfg, api_keys, vid)
                    stats["analyzed"] += 1
                clear_failure(conn, vid)
            except Exception as e:  # noqa: BLE001
                if is_youtube_block(e):
                    # blokada IP/anty-bot - to nie wina filmu; nie liczymy proby, konczymy przebieg
                    log("  [BLOCKED] YouTube blokuje pobieranie transkrypcji z tego IP. "
                        "Ustaw sekret YT_PROXY_URL albo uruchom pipeline z innej sieci.")
                    stats["blocked"] = True
                    break
                log(f"  [ERROR] {vid} ({stage}): {str(e)[:300]}")
                record_failure(conn, vid, stage, str(e))
                stats["failed"] += 1
            time.sleep(2)

    conn.close()
    log(f"[DONE] {stats}")

    if args.export:
        import subprocess
        rc = subprocess.run([sys.executable, str(ROOT / "export_site_data.py"), "--db", args.db], cwd=ROOT).returncode
        if rc != 0:
            return rc

    # blad tylko gdy nic sie nie udalo, a byly porazki (np. YouTube zablokowal IP)
    if stats.get("blocked") and not (stats["new_transcripts"] or stats["analyzed"]):
        return 3
    return 1 if stats["failed"] and not (stats["new_transcripts"] or stats["analyzed"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
