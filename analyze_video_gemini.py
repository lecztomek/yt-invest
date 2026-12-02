#!/usr/bin/env python3
import argparse
import json
import random
import sqlite3
import sys
import time
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationError
from google import genai
from google.genai import types


ALLOWED_RECOMMENDATIONS = {
    "strong_buy",
    "weak_buy",
    "pass",
    "weak_sell",
    "strong_sell",
}


class InstrumentResult(BaseModel):
    instrument: str = Field(min_length=1, max_length=100)
    coverage_status: Literal["mentioned", "not_mentioned"]
    recommendation: Optional[
        Literal[
            "strong_buy",
            "weak_buy",
            "pass",
            "weak_sell",
            "strong_sell",
        ]
    ] = None
    reason: str = Field(min_length=1, max_length=500)


class RecommendationBatch(BaseModel):
    items: list[InstrumentResult]


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip()


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_recommendations (
            youtube_video_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_model TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            instrument TEXT NOT NULL,
            coverage_status TEXT NOT NULL CHECK (
                coverage_status IN ('mentioned', 'not_mentioned')
            ),
            recommendation TEXT CHECK (
                recommendation IN (
                    'strong_buy',
                    'weak_buy',
                    'pass',
                    'weak_sell',
                    'strong_sell'
                ) OR recommendation IS NULL
            ),
            reason TEXT NOT NULL,
            channel_name TEXT NOT NULL,
            published_at TEXT,
            raw_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (youtube_video_id, provider, prompt_version, instrument)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_llm_recommendations_lookup
        ON llm_recommendations (youtube_video_id, provider, prompt_version)
        """
    )
    conn.commit()


def get_transcript_row(conn: sqlite3.Connection, video_id: str) -> sqlite3.Row | None:
    conn.row_factory = sqlite3.Row
    return conn.execute(
        """
        SELECT youtube_video_id, channel_name, published_at, transcript_text
        FROM transcripts
        WHERE youtube_video_id = ?
        LIMIT 1
        """,
        (video_id,),
    ).fetchone()


def get_existing_count(
    conn: sqlite3.Connection,
    video_id: str,
    provider: str,
    prompt_version: str,
) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*)
        FROM llm_recommendations
        WHERE youtube_video_id = ?
          AND provider = ?
          AND prompt_version = ?
        """,
        (video_id, provider, prompt_version),
    ).fetchone()
    return int(row[0]) if row else 0


def delete_existing_rows(
    conn: sqlite3.Connection,
    video_id: str,
    provider: str,
    prompt_version: str,
) -> None:
    conn.execute(
        """
        DELETE FROM llm_recommendations
        WHERE youtube_video_id = ?
          AND provider = ?
          AND prompt_version = ?
        """,
        (video_id, provider, prompt_version),
    )
    conn.commit()


def build_user_prompt(
    *,
    video_id: str,
    channel_name: str,
    published_at: str | None,
    instruments: list[str],
    transcript: str,
) -> str:
    published_at_value = published_at or "unknown"
    instruments_text = ", ".join(instruments)

    return f"""Metadane:
- youtube_video_id: {video_id}
- channel_name: {channel_name}
- published_at: {published_at_value}

Lista instrumentow do oceny:
{instruments_text}

Transkrypcja:
{transcript}
"""


def is_retryable_gemini_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    markers = [
        "429",
        "500",
        "502",
        "503",
        "504",
        "resource_exhausted",
        "quota",
        "rate limit",
        "too many requests",
        "unavailable",
        "deadline exceeded",
        "timed out",
        "timeout",
        "internal",
        "backend error",
    ]
    return any(marker in msg for marker in markers)


def get_randomized_keys(api_keys: list[str]) -> list[tuple[int, str]]:
    clean_keys = [(idx, key.strip()) for idx, key in enumerate(api_keys) if key and key.strip()]
    if not clean_keys:
        raise RuntimeError("Brak aktywnych kluczy Gemini w configu.")
    random.shuffle(clean_keys)
    return clean_keys


def call_gemini_with_random_keys(
    *,
    api_keys: list[str],
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_retries: int = 20,
    base_delay: float = 2.0,
    max_delay: float = 90.0,
) -> tuple[RecommendationBatch, int]:
    last_exc = None

    for attempt in range(1, max_retries + 1):
        randomized_keys = get_randomized_keys(api_keys)

        for key_index, api_key in randomized_keys:
            try:
                client = genai.Client(api_key=api_key)

                response = client.models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        response_schema=RecommendationBatch,
                    ),
                )

                if getattr(response, "parsed", None) is not None:
                    parsed = response.parsed
                    if isinstance(parsed, RecommendationBatch):
                        return parsed, key_index
                    return RecommendationBatch.model_validate(parsed), key_index

                if not getattr(response, "text", None):
                    raise RuntimeError("Gemini nie zwrocil ani parsed, ani text.")

                return RecommendationBatch.model_validate_json(response.text), key_index

            except Exception as e:
                last_exc = e

                if is_retryable_gemini_error(e):
                    print(
                        f"[WARN] Proba {attempt}/{max_retries}, key_index={key_index}, "
                        f"blad retryable: {e}"
                    )
                    continue

                raise

        if attempt < max_retries:
            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
            jitter = random.uniform(0, delay * 0.25)
            sleep_for = delay + jitter

            print(
                f"[WARN] Wszystkie klucze zawiodly w probie {attempt}/{max_retries}. "
                f"Usypiam na {sleep_for:.1f}s przed kolejna proba."
            )
            time.sleep(sleep_for)

    raise RuntimeError(
        f"Wszystkie klucze Gemini zawiodly po {max_retries} probach. "
        f"Ostatni blad: {last_exc}"
    )


def normalize_results(
    batch: RecommendationBatch,
    configured_instruments: list[str],
) -> RecommendationBatch:
    expected = [x.strip().lower() for x in configured_instruments]

    returned: dict[str, InstrumentResult] = {}
    for item in batch.items:
        instrument = item.instrument.strip().lower()

        if instrument in returned:
            raise ValueError(f"Duplicate instrument in model output: {instrument}")

        returned[instrument] = item

    normalized_items = []

    for instrument in expected:
        item = returned.get(instrument)

        if item is None:
            normalized_items.append(
                InstrumentResult(
                    instrument=instrument,
                    coverage_status="not_mentioned",
                    recommendation=None,
                    reason="No mention of the instrument in the transcript.",
                )
            )
            continue

        coverage_status = item.coverage_status
        recommendation = item.recommendation
        reason = item.reason.strip() if item.reason else ""

        if coverage_status == "not_mentioned":
            normalized_items.append(
                InstrumentResult(
                    instrument=instrument,
                    coverage_status="not_mentioned",
                    recommendation=None,
                    reason=reason or "Brak wzmianki o instrumencie w transkrypcji.",
                )
            )
            continue

        if recommendation is not None and recommendation not in ALLOWED_RECOMMENDATIONS:
            raise ValueError(f"Invalid recommendation for {instrument}: {recommendation}")

        normalized_items.append(
            InstrumentResult(
                instrument=instrument,
                coverage_status="mentioned",
                recommendation=recommendation,
                reason=reason or "Instrument został wspomniany, ale nie padła jednoznaczna rekomendacja.",
            )
        )

    return RecommendationBatch(items=normalized_items)


def save_results(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    channel_name: str,
    published_at: str | None,
    provider: str,
    provider_model: str,
    prompt_version: str,
    batch: RecommendationBatch,
) -> None:
    raw_json = batch.model_dump_json(ensure_ascii=False)

    with conn:
        for item in batch.items:
            conn.execute(
                """
                INSERT INTO llm_recommendations (
                    youtube_video_id,
                    provider,
                    provider_model,
                    prompt_version,
                    instrument,
                    coverage_status,
                    recommendation,
                    reason,
                    channel_name,
                    published_at,
                    raw_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    video_id,
                    provider,
                    provider_model,
                    prompt_version,
                    item.instrument,
                    item.coverage_status,
                    item.recommendation,
                    item.reason,
                    channel_name,
                    published_at,
                    raw_json,
                    now_utc_iso(),
                ),
            )


def run_gemini(
    *,
    conn: sqlite3.Connection,
    gemini_cfg: dict,
    prompt_version: str,
    system_prompt: str,
    instruments: list[str],
    transcript_row: sqlite3.Row,
) -> None:
    provider = "gemini"
    video_id = transcript_row["youtube_video_id"]
    channel_name = transcript_row["channel_name"]
    published_at = transcript_row["published_at"]
    transcript_text = transcript_row["transcript_text"]

    expected_count = len(instruments)
    existing_count = get_existing_count(conn, video_id, provider, prompt_version)

    if existing_count == expected_count:
        print(f"[SKIP] gemini: komplet rekordow juz istnieje dla video_id={video_id}")
        return

    if 0 < existing_count < expected_count:
        print(
            f"[WARN] gemini: znaleziono niepelny zapis ({existing_count}/{expected_count}), "
            f"czyszcze i licze od nowa"
        )
        delete_existing_rows(conn, video_id, provider, prompt_version)

    user_prompt = build_user_prompt(
        video_id=video_id,
        channel_name=channel_name,
        published_at=published_at,
        instruments=instruments,
        transcript=transcript_text,
    )

    model = gemini_cfg["model"]
    api_keys = gemini_cfg["api_keys"]

    batch, used_key_index = call_gemini_with_random_keys(
        api_keys=api_keys,
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        max_retries=20,
        base_delay=2.0,
        max_delay=90.0,
    )

    batch = normalize_results(batch, instruments)

    save_results(
        conn,
        video_id=video_id,
        channel_name=channel_name,
        published_at=published_at,
        provider=provider,
        provider_model=model,
        prompt_version=prompt_version,
        batch=batch,
    )

    print(
        f"[OK] gemini: zapisano {len(batch.items)} rekordow dla video_id={video_id} "
        f"(uzyty key_index={used_key_index})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Analiza transkrypcji z bazy przez Gemini.")
    parser.add_argument("video_id", help="youtube_video_id")
    parser.add_argument("--db", default="transcripts.db", help="Sciezka do SQLite")
    parser.add_argument("--config", default="llm_config.json", help="Sciezka do configu JSON")
    args = parser.parse_args()

    try:
        config = load_json(args.config)
        prompt_version = config["prompt_version"]
        system_prompt = load_text(config["system_prompt_path"])
        instruments = [x.strip().lower() for x in config["instruments"]]
        providers = config["providers"]

        if not instruments:
            raise RuntimeError("Lista instrumentow w configu jest pusta.")

        gemini_cfg = providers.get("gemini")
        if not gemini_cfg:
            raise RuntimeError("Brak sekcji providers.gemini w configu.")
        if not gemini_cfg.get("enabled", False):
            raise RuntimeError("Gemini jest wylaczone w configu.")

        conn = sqlite3.connect(args.db)
        init_db(conn)

        row = get_transcript_row(conn, args.video_id)
        if row is None:
            raise RuntimeError(f"Nie znaleziono video_id={args.video_id} w tabeli transcripts.")

        run_gemini(
            conn=conn,
            gemini_cfg=gemini_cfg,
            prompt_version=prompt_version,
            system_prompt=system_prompt,
            instruments=instruments,
            transcript_row=row,
        )

        return 0

    except (ValidationError, ValueError, RuntimeError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"[ERROR] Nieoczekiwany blad: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())