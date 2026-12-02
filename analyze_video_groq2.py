#!/usr/bin/env python3
import argparse
import json
import random
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple, Literal

from groq import Groq
from pydantic import BaseModel, ConfigDict, Field, ValidationError


ALLOWED_RECOMMENDATIONS = {
    "strong_buy",
    "weak_buy",
    "pass",
    "weak_sell",
    "strong_sell",
}

RECOMMENDATION_SCORE = {
    "strong_sell": -2,
    "weak_sell": -1,
    "pass": 0,
    None: 0,
    "weak_buy": 1,
    "strong_buy": 2,
}


class InstrumentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument: str = Field(..., min_length=1, max_length=100)
    coverage_status: Literal["mentioned", "not_mentioned"]
    recommendation: Optional[
        Literal[
            "strong_buy",
            "weak_buy",
            "pass",
            "weak_sell",
            "strong_sell",
        ]
    ] = Field(...)
    reason: str = Field(..., min_length=1, max_length=500)


class RecommendationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: List[InstrumentResult]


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


def get_transcript_row(conn: sqlite3.Connection, video_id: str):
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


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def split_into_sentences(text: str) -> List[str]:
    text = normalize_whitespace(text)
    if not text:
        return []

    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.strip() for p in parts if p.strip()]


def split_words_near_half(text: str, overlap_words: int = 50) -> Tuple[str, str]:
    words = normalize_whitespace(text).split()
    if not words:
        return "", ""

    if len(words) == 1:
        return words[0], words[0]

    mid = max(1, min(len(words) - 1, len(words) // 2))

    first_end = min(len(words), mid + overlap_words)
    second_start = max(0, mid - overlap_words)

    first = " ".join(words[:first_end]).strip()
    second = " ".join(words[second_start:]).strip()

    return first, second


def split_transcript_in_half(
    text: str,
    overlap_sentences: int = 2,
    overlap_words_fallback: int = 50,
) -> Tuple[str, str]:
    text = normalize_whitespace(text)
    if not text:
        return "", ""

    sentences = split_into_sentences(text)

    if len(sentences) < 2:
        return split_words_near_half(text, overlap_words=overlap_words_fallback)

    total_chars = sum(len(s) for s in sentences)
    target = total_chars / 2

    best_idx = 1
    best_diff = float("inf")
    running = 0

    for i in range(1, len(sentences)):
        running += len(sentences[i - 1])
        diff = abs(running - target)
        if diff < best_diff:
            best_diff = diff
            best_idx = i

    first_end = min(len(sentences), best_idx + overlap_sentences)
    second_start = max(0, best_idx - overlap_sentences)

    first = " ".join(sentences[:first_end]).strip()
    second = " ".join(sentences[second_start:]).strip()

    if not first or not second:
        return split_words_near_half(text, overlap_words=overlap_words_fallback)

    return first, second


def build_user_prompt(
    *,
    video_id: str,
    channel_name: str,
    published_at: Optional[str],
    instruments: List[str],
    transcript: str,
) -> str:
    published_at_value = published_at or "unknown"
    instruments_text = ", ".join(instruments)

    return f"""Video metadata:
- youtube_video_id: {video_id}
- channel_name: {channel_name}
- published_at: {published_at_value}

Instrument list:
{instruments_text}

Important:
- Return instrument names exactly as provided in the instrument list.
- Do not translate, rename, expand, or normalize instrument names on your own.

Transcript:
{transcript}
"""


def build_response_format() -> dict:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "recommendation_batch",
            "strict": True,
            "schema": RecommendationBatch.model_json_schema(),
        },
    }


def is_retryable_groq_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    markers = [
        "429",
        "500",
        "502",
        "503",
        "504",
        "rate limit",
        "too many requests",
        "unavailable",
        "internal server error",
        "timeout",
        "timed out",
    ]
    return any(marker in msg for marker in markers)


def get_randomized_keys(api_keys: List[str]) -> List[Tuple[int, str]]:
    clean_keys = [(idx, key.strip()) for idx, key in enumerate(api_keys) if key and key.strip()]
    if not clean_keys:
        raise RuntimeError("Brak aktywnych kluczy Groq w configu.")
    random.shuffle(clean_keys)
    return clean_keys


def call_groq_with_random_keys(
    *,
    api_keys: List[str],
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_retries: int = 5,
    base_delay: float = 2.0,
    max_delay: float = 30.0,
) -> Tuple[RecommendationBatch, int]:
    last_exc = None
    response_format = build_response_format()

    for attempt in range(1, max_retries + 1):
        randomized_keys = get_randomized_keys(api_keys)

        for key_index, api_key in randomized_keys:
            try:
                client = Groq(api_key=api_key)

                response = client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format=response_format,
                    temperature=0,
                )

                message = response.choices[0].message
                if message is None or not message.content:
                    raise RuntimeError("Pusta odpowiedz modelu.")

                parsed = json.loads(message.content)
                batch = RecommendationBatch.model_validate(parsed)
                return batch, key_index

            except Exception as e:
                last_exc = e

                if is_retryable_groq_error(e):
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
        f"Wszystkie klucze Groq zawiodly po {max_retries} probach. "
        f"Ostatni blad: {last_exc}"
    )


def normalize_results(
    batch: RecommendationBatch,
    configured_instruments: List[str],
) -> RecommendationBatch:
    expected = [x.strip().lower() for x in configured_instruments]

    returned: Dict[str, InstrumentResult] = {}
    for item in batch.items:
        instrument = item.instrument.strip().lower()

        if instrument in returned:
            raise ValueError(f"Duplikat instrumentu w odpowiedzi modelu: {instrument}")

        returned[instrument] = item

    normalized_items: List[InstrumentResult] = []

    for instrument in expected:
        item = returned.get(instrument)

        if item is None:
            normalized_items.append(
                InstrumentResult(
                    instrument=instrument,
                    coverage_status="not_mentioned",
                    recommendation=None,
                    reason="Brak wzmianki o instrumencie w transkrypcji.",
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
            raise ValueError(f"Niepoprawna rekomendacja dla {instrument}: {recommendation}")

        normalized_items.append(
            InstrumentResult(
                instrument=instrument,
                coverage_status="mentioned",
                recommendation=recommendation,
                reason=reason or "Instrument został wspomniany, ale nie padła jednoznaczna rekomendacja.",
            )
        )

    return RecommendationBatch(items=normalized_items)


def merge_single_result(a: InstrumentResult, b: InstrumentResult) -> InstrumentResult:
    if a.coverage_status == "not_mentioned" and b.coverage_status == "not_mentioned":
        return InstrumentResult(
            instrument=a.instrument,
            coverage_status="not_mentioned",
            recommendation=None,
            reason="Brak wzmianki o instrumencie w transkrypcji.",
        )

    if a.coverage_status == "mentioned" and b.coverage_status == "not_mentioned":
        return InstrumentResult(
            instrument=a.instrument,
            coverage_status="mentioned",
            recommendation=a.recommendation if a.recommendation is not None else "pass",
            reason=a.reason or "Instrument został wspomniany, ale nie padła jednoznaczna rekomendacja.",
        )

    if a.coverage_status == "not_mentioned" and b.coverage_status == "mentioned":
        return InstrumentResult(
            instrument=a.instrument,
            coverage_status="mentioned",
            recommendation=b.recommendation if b.recommendation is not None else "pass",
            reason=b.reason or "Instrument został wspomniany, ale nie padła jednoznaczna rekomendacja.",
        )

    ra = a.recommendation if a.recommendation is not None else "pass"
    rb = b.recommendation if b.recommendation is not None else "pass"

    sa = RECOMMENDATION_SCORE[ra]
    sb = RECOMMENDATION_SCORE[rb]

    if sa > 0 and sb > 0:
        final_rec = ra if abs(sa) >= abs(sb) else rb
    elif sa < 0 and sb < 0:
        final_rec = ra if abs(sa) >= abs(sb) else rb
    elif sa == 0 and sb != 0:
        final_rec = rb
    elif sb == 0 and sa != 0:
        final_rec = ra
    elif sa == 0 and sb == 0:
        final_rec = "pass"
    else:
        final_rec = "pass"

    if final_rec == rb and b.reason.strip():
        final_reason = b.reason.strip()
    elif a.reason.strip():
        final_reason = a.reason.strip()
    elif b.reason.strip():
        final_reason = b.reason.strip()
    else:
        final_reason = "Instrument został wspomniany, ale nie padła jednoznaczna rekomendacja."

    if final_rec == "pass" and not final_reason:
        final_reason = "Instrument został omówiony, ale końcowy wydźwięk pozostaje neutralny."

    return InstrumentResult(
        instrument=a.instrument,
        coverage_status="mentioned",
        recommendation=final_rec,
        reason=final_reason,
    )


def merge_batches(
    first_batch: RecommendationBatch,
    second_batch: RecommendationBatch,
    instruments: List[str],
) -> RecommendationBatch:
    first_map = {item.instrument.strip().lower(): item for item in first_batch.items}
    second_map = {item.instrument.strip().lower(): item for item in second_batch.items}

    merged_items: List[InstrumentResult] = []

    for instrument in [x.strip().lower() for x in instruments]:
        a = first_map.get(
            instrument,
            InstrumentResult(
                instrument=instrument,
                coverage_status="not_mentioned",
                recommendation=None,
                reason="Brak wzmianki o instrumencie w transkrypcji.",
            ),
        )
        b = second_map.get(
            instrument,
            InstrumentResult(
                instrument=instrument,
                coverage_status="not_mentioned",
                recommendation=None,
                reason="Brak wzmianki o instrumencie w transkrypcji.",
            ),
        )

        merged_items.append(merge_single_result(a, b))

    return RecommendationBatch(items=merged_items)


def save_results(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    channel_name: str,
    published_at: Optional[str],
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


def run_groq(
    *,
    conn: sqlite3.Connection,
    groq_cfg: dict,
    prompt_version: str,
    system_prompt: str,
    instruments: List[str],
    transcript_row,
) -> None:
    provider = "groq"
    video_id = transcript_row["youtube_video_id"]
    channel_name = transcript_row["channel_name"]
    published_at = transcript_row["published_at"]
    transcript_text = transcript_row["transcript_text"]

    expected_count = len(instruments)
    existing_count = get_existing_count(conn, video_id, provider, prompt_version)

    if existing_count == expected_count:
        print(f"[SKIP] groq: komplet rekordow juz istnieje dla video_id={video_id}")
        return

    if 0 < existing_count < expected_count:
        print(
            f"[WARN] groq: znaleziono niepelny zapis ({existing_count}/{expected_count}), "
            f"czyszcze i licze od nowa"
        )
        delete_existing_rows(conn, video_id, provider, prompt_version)

    model = groq_cfg["model"]
    api_keys = groq_cfg["api_keys"]
    max_retries = int(groq_cfg.get("max_retries", 5))
    base_delay = float(groq_cfg.get("base_delay_seconds", 2.0))
    max_delay = float(groq_cfg.get("max_delay_seconds", 30.0))
    overlap_sentences = int(groq_cfg.get("split_overlap_sentences", 2))
    overlap_words_fallback = int(groq_cfg.get("split_overlap_words_fallback", 50))

    first_half, second_half = split_transcript_in_half(
        transcript_text,
        overlap_sentences=overlap_sentences,
        overlap_words_fallback=overlap_words_fallback,
    )

    print(
        f"[INFO] split transcript: total_chars={len(transcript_text)}, "
        f"first_chars={len(first_half)}, second_chars={len(second_half)}, "
        f"overlap_sentences={overlap_sentences}"
    )

    prompt_1 = build_user_prompt(
        video_id=video_id,
        channel_name=channel_name,
        published_at=published_at,
        instruments=instruments,
        transcript=first_half,
    )

    prompt_2 = build_user_prompt(
        video_id=video_id,
        channel_name=channel_name,
        published_at=published_at,
        instruments=instruments,
        transcript=second_half,
    )

    batch_1, key_idx_1 = call_groq_with_random_keys(
        api_keys=api_keys,
        model=model,
        system_prompt=system_prompt,
        user_prompt=prompt_1,
        max_retries=max_retries,
        base_delay=base_delay,
        max_delay=max_delay,
    )

    time.sleep(30)

    batch_2, key_idx_2 = call_groq_with_random_keys(
        api_keys=api_keys,
        model=model,
        system_prompt=system_prompt,
        user_prompt=prompt_2,
        max_retries=max_retries,
        base_delay=base_delay,
        max_delay=max_delay,
    )

    batch_1 = normalize_results(batch_1, instruments)
    batch_2 = normalize_results(batch_2, instruments)

    final_batch = merge_batches(batch_1, batch_2, instruments)

    save_results(
        conn,
        video_id=video_id,
        channel_name=channel_name,
        published_at=published_at,
        provider=provider,
        provider_model=model,
        prompt_version=prompt_version,
        batch=final_batch,
    )

    print(
        f"[OK] groq: zapisano {len(final_batch.items)} rekordow dla video_id={video_id} "
        f"(key_index_1={key_idx_1}, key_index_2={key_idx_2})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Analiza transkrypcji z bazy przez Groq.")
    parser.add_argument("video_id", help="youtube_video_id")
    parser.add_argument("--db", default="transcripts.db", help="Sciezka do SQLite")
    parser.add_argument("--config", default="llm_config_groq.json", help="Sciezka do configu JSON")
    args = parser.parse_args()

    conn = None

    try:
        config = load_json(args.config)
        prompt_version = config["prompt_version"]
        system_prompt = load_text(config["system_prompt_path"])
        instruments = [x.strip().lower() for x in config["instruments"]]
        providers = config["providers"]

        if not instruments:
            raise RuntimeError("Lista instrumentow w configu jest pusta.")

        groq_cfg = providers.get("groq")
        if not groq_cfg:
            raise RuntimeError("Brak sekcji providers.groq w configu.")
        if not groq_cfg.get("enabled", False):
            raise RuntimeError("Groq jest wylaczone w configu.")

        conn = sqlite3.connect(args.db, timeout=60)
        conn.execute("PRAGMA busy_timeout = 60000")
        conn.execute("PRAGMA journal_mode=WAL")

        init_db(conn)

        row = get_transcript_row(conn, args.video_id)
        if row is None:
            raise RuntimeError(f"Nie znaleziono video_id={args.video_id} w tabeli transcripts.")

        run_groq(
            conn=conn,
            groq_cfg=groq_cfg,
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
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())