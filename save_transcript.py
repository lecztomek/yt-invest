#!/usr/bin/env python3
import argparse
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi


DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS transcripts (
    youtube_video_id TEXT PRIMARY KEY,
    channel_name TEXT NOT NULL,
    published_at TEXT,
    transcript_text TEXT NOT NULL,
    language_code TEXT,
    language_name TEXT,
    is_generated INTEGER NOT NULL DEFAULT 0,
    video_url TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

CREATE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_transcripts_channel_name ON transcripts(channel_name);",
    "CREATE INDEX IF NOT EXISTS idx_transcripts_published_at ON transcripts(published_at);",
]


def extract_video_id(url: str) -> str:
    parsed = urlparse(url)

    if parsed.netloc in {"youtu.be", "www.youtu.be"}:
        video_id = parsed.path.strip("/").split("/")[0]
        if video_id:
            return video_id

    if "youtube.com" in parsed.netloc or "m.youtube.com" in parsed.netloc:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]

        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            return parts[1]

    match = re.search(r"(?:v=|/)([A-Za-z0-9_-]{11})(?:[?&/]|$)", url)
    if match:
        return match.group(1)

    raise ValueError("Nie udało się wyciągnąć video_id z URL.")


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(DB_SCHEMA)
    for stmt in CREATE_INDEXES:
        conn.execute(stmt)
    conn.commit()


def transcript_exists(conn: sqlite3.Connection, video_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM transcripts WHERE youtube_video_id = ? LIMIT 1",
        (video_id,),
    ).fetchone()
    return row is not None


def get_video_metadata(url: str) -> dict:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    # channel/uploader zależy od tego, co zwróci extractor
    channel_name = (
        info.get("channel")
        or info.get("uploader")
        or info.get("channel_id")
        or "unknown"
    )

    published_at = normalize_published_at(info)

    return {
        "channel_name": channel_name,
        "published_at": published_at,
    }


def normalize_published_at(info: dict) -> str | None:
    # Najpierw timestampy unixowe
    for key in ("release_timestamp", "timestamp", "modified_timestamp"):
        value = info.get(key)
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()

    # Potem upload_date w formacie YYYYMMDD
    upload_date = info.get("upload_date")
    if isinstance(upload_date, str) and len(upload_date) == 8 and upload_date.isdigit():
        try:
            dt = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)
            return dt.isoformat()
        except ValueError:
            return None

    return None


def fetch_transcript(video_id: str, languages: list[str]) -> dict:
    api = YouTubeTranscriptApi()
    transcript = api.fetch(video_id, languages=languages)
    raw = transcript.to_raw_data()
    transcript_text = " ".join(
        chunk["text"].strip()
        for chunk in raw
        if chunk.get("text") and chunk["text"].strip()
    )

    return {
        "transcript_text": transcript_text,
        "language_code": transcript.language_code,
        "language_name": transcript.language,
        "is_generated": int(bool(transcript.is_generated)),
    }


def insert_transcript(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    channel_name: str,
    published_at: str | None,
    transcript_text: str,
    language_code: str | None,
    language_name: str | None,
    is_generated: int,
    video_url: str,
) -> None:
    conn.execute(
        """
        INSERT INTO transcripts (
            youtube_video_id,
            channel_name,
            published_at,
            transcript_text,
            language_code,
            language_name,
            is_generated,
            video_url,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            video_id,
            channel_name,
            published_at,
            transcript_text,
            language_code,
            language_name,
            is_generated,
            video_url,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Pobierz transkrypcję z YouTube i zapisz do lokalnej bazy SQLite."
    )
    parser.add_argument("url", help="Pełny URL filmu YouTube")
    parser.add_argument(
        "--db",
        default="transcripts.db",
        help="Ścieżka do pliku SQLite, domyślnie: transcripts.db",
    )
    parser.add_argument(
        "--languages",
        nargs="+",
        default=["pl", "en"],
        help="Priorytet języków, np. --languages pl en",
    )
    args = parser.parse_args()

    try:
        video_id = extract_video_id(args.url)
        db_path = Path(args.db)

        conn = sqlite3.connect(db_path)
        init_db(conn)

        if transcript_exists(conn, video_id):
            print(f"[SKIP] video_id={video_id} już istnieje w bazie")
            return 0

        metadata = get_video_metadata(args.url)
        transcript_data = fetch_transcript(video_id, args.languages)

        insert_transcript(
            conn,
            video_id=video_id,
            channel_name=metadata["channel_name"],
            published_at=metadata["published_at"],
            transcript_text=transcript_data["transcript_text"],
            language_code=transcript_data["language_code"],
            language_name=transcript_data["language_name"],
            is_generated=transcript_data["is_generated"],
            video_url=args.url,
        )

        print(f"[OK] zapisano video_id={video_id}")
        print(f"      channel_name={metadata['channel_name']}")
        print(f"      published_at={metadata['published_at']}")
        print(f"      language={transcript_data['language_code']}")
        print(f"      is_generated={bool(transcript_data['is_generated'])}")
        return 0

    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())