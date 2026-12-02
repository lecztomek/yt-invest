#!/usr/bin/env python3
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Literal, Optional

import requests
from pydantic import BaseModel, Field, ValidationError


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

    return f"""Metadata:
- youtube_video_id: {video_id}
- channel_name: {channel_name}
- published_at: {published_at_value}

Instruments to evaluate:
{instruments_text}

Transcript:
{transcript}
"""


def call_ollama(
    *,
    base_url: str,
    model: str,
    timeout_seconds: int,
    system_prompt: str,
    user_prompt: str,
) -> RecommendationBatch:
    url = base_url.rstrip("/") + "/api/generate"

    payload = {
        "model": model,
        "system": system_prompt,
        "prompt": user_prompt,
        "stream": False,
        "think": False,
        "format": RecommendationBatch.model_json_schema(),
        "options": {
            "temperature": 0
        }
    }

    response = requests.post(url, json=payload, timeout=timeout_seconds)
    response.raise_for_status()

    data = response.json()
    raw_response = data.get("response", "")
    if not raw_response:
        raise RuntimeError("Ollama returned an empty response field.")

    return RecommendationBatch.model_validate_json(raw_response)


def normalize_results(
    batch: RecommendationBatch,
    configured_instruments: list[str],
) -> RecommendationBatch:
    expected = [x.strip().lower() for x in configured_instruments]
    expected_set = set(expected)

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

        if instrument not in expected_set:
            continue

        coverage_status = item.coverage_status
        recommendation = item.recommendation
        reason = item.reason.strip()

        if coverage_status == "not_mentioned":
            normalized_items.append(
                InstrumentResult(
                    instrument=instrument,
                    coverage_status="not_mentioned",
                    recommendation=None,
                    reason=reason or "No mention of the instrument in the transcript.",
                )
            )
            continue

        if recommendation is None:
            raise ValueError(
                f"Instrument {instrument} has coverage_status=mentioned but recommendation=None"
            )

        if recommendation not in ALLOWED_RECOMMENDATIONS:
            raise ValueError(
                f"Invalid recommendation for {instrument}: {recommendation}"
            )

        normalized_items.append(
            InstrumentResult(
                instrument=instrument,
                coverage_status="mentioned",
                recommendation=recommendation,
                reason=reason,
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
    raw_json = batch.model_dump_json()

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


def run_ollama(
    *,
    conn: sqlite3.Connection,
    ollama_cfg: dict,
    prompt_version: str,
    system_prompt: str,
    instruments: list[str],
    transcript_row: sqlite3.Row,
) -> None:
    provider = "ollama"
    video_id = transcript_row["youtube_video_id"]
    channel_name = transcript_row["channel_name"]
    published_at = transcript_row["published_at"]
    transcript_text = transcript_row["transcript_text"]

    expected_count = len(instruments)
    existing_count = get_existing_count(conn, video_id, provider, prompt_version)

    if existing_count == expected_count:
        print(f"[SKIP] ollama: complete records already exist for video_id={video_id}")
        return

    if 0 < existing_count < expected_count:
        print(
            f"[WARN] ollama: found incomplete records ({existing_count}/{expected_count}), "
            f"deleting and recalculating"
        )
        delete_existing_rows(conn, video_id, provider, prompt_version)

    user_prompt = build_user_prompt(
        video_id=video_id,
        channel_name=channel_name,
        published_at=published_at,
        instruments=instruments,
        transcript=transcript_text,
    )

    model = ollama_cfg["model"]
    base_url = ollama_cfg.get("base_url", "http://localhost:11434")
    timeout_seconds = int(ollama_cfg.get("timeout_seconds", 300))

    batch = call_ollama(
        base_url=base_url,
        model=model,
        timeout_seconds=timeout_seconds,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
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
        f"[OK] ollama: saved {len(batch.items)} records for video_id={video_id} "
        f"(model={model})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze transcript from SQLite using local Ollama.")
    parser.add_argument("video_id", help="youtube_video_id")
    parser.add_argument("--db", default="transcripts.db", help="Path to SQLite database")
    parser.add_argument("--config", default="llm_config.json", help="Path to JSON config")
    args = parser.parse_args()

    try:
        config = load_json(args.config)
        prompt_version = config["prompt_version"]
        system_prompt = load_text(config["system_prompt_path"])
        instruments = [x.strip().lower() for x in config["instruments"]]
        providers = config["providers"]

        if not instruments:
            raise RuntimeError("Instrument list in config is empty.")

        ollama_cfg = providers.get("ollama")
        if not ollama_cfg:
            raise RuntimeError("Missing providers.ollama section in config.")
        if not ollama_cfg.get("enabled", False):
            raise RuntimeError("Ollama is disabled in config.")

        conn = sqlite3.connect(args.db)
        init_db(conn)

        row = get_transcript_row(conn, args.video_id)
        if row is None:
            raise RuntimeError(f"video_id={args.video_id} not found in transcripts table.")

        run_ollama(
            conn=conn,
            ollama_cfg=ollama_cfg,
            prompt_version=prompt_version,
            system_prompt=system_prompt,
            instruments=instruments,
            transcript_row=row,
        )

        return 0

    except requests.HTTPError as e:
        response_text = ""
        try:
            response_text = e.response.text
        except Exception:
            pass
        print(f"[ERROR] Ollama HTTP error: {e} {response_text}", file=sys.stderr)
        return 1
    except requests.RequestException as e:
        print(f"[ERROR] Could not connect to Ollama: {e}", file=sys.stderr)
        return 1
    except (ValidationError, ValueError, RuntimeError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"[ERROR] Unexpected error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())