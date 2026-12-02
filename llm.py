"""Analiza transkrypcji w Gemini (prompt v10+): pozycja autora, oczekiwanie krotkoterminowe, poziomy cenowe."""
from __future__ import annotations

import random
import time
from typing import Literal, Optional

from pydantic import BaseModel, Field

Rec = Literal["strong_buy", "weak_buy", "pass", "weak_sell", "strong_sell"]


class Level(BaseModel):
    type: Literal["target", "support", "resistance", "stop", "entry"]
    price: float


class InstrumentCall(BaseModel):
    instrument: str = Field(min_length=1, max_length=100)
    coverage_status: Literal["mentioned", "not_mentioned"]
    statement_type: Optional[Literal["forecast", "action", "conditional", "description"]] = None
    recommendation: Optional[Rec] = None
    short_term_view: Optional[Literal["up", "down", "sideways"]] = None
    levels: list[Level] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=500)


class CallBatch(BaseModel):
    items: list[InstrumentCall]


NOT_MENTIONED = "Brak wzmianki o instrumencie w transkrypcji."


class QuotaExhausted(RuntimeError):
    """Dzienny limit Gemini wyczerpany na wszystkich kluczach - nie ma sensu ponawiac."""


class GeminiUnavailable(RuntimeError):
    """Chwilowa niedostepnosc / przeciazenie Gemini - to nie wina filmu, sprobuj w nastepnym przebiegu."""


def instrument_list_text(instruments: list[dict]) -> str:
    return "\n".join(f"- {i['key']}: {i.get('description', i['key'])}" for i in instruments)


def build_user_prompt(*, video_id: str, channel: str, published_at: str | None, title: str | None,
                      instruments: list[dict], transcript: str) -> str:
    return f"""Metadata:
- youtube_video_id: {video_id}
- channel: {channel}
- title: {title or "unknown"}
- published_at: {published_at or "unknown"}

Instruments (key: description):
{instrument_list_text(instruments)}

Transcript:
{transcript}
"""


def _is_daily_quota(msg: str) -> bool:
    m = msg.lower()
    return ("resource_exhausted" in m or "quota" in m) and ("per day" in m or "perday" in m or "daily" in m)


def _is_retryable(msg: str) -> bool:
    m = msg.lower()
    return any(x in m for x in ("429", "500", "502", "503", "504", "resource_exhausted", "unavailable",
                                "deadline", "timeout", "timed out", "internal", "overloaded"))


def call_gemini(*, api_keys: list[str], model: str, system_prompt: str, user_prompt: str,
                max_rounds: int = 3, thinking_budget: int | None = None) -> CallBatch:
    from google import genai
    from google.genai import types

    keys = [k for k in api_keys if k]
    clients = {k: genai.Client(api_key=k) for k in keys}  # referencja musi zyc - inaczej klient zamyka polaczenie
    exhausted: set[str] = set()
    last = None
    for rnd in range(max_rounds):
        random.shuffle(keys)
        for key in keys:
            if key in exhausted:
                continue
            try:
                resp = clients[key].models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        response_schema=CallBatch,
                        temperature=0,
                        thinking_config=(types.ThinkingConfig(thinking_budget=thinking_budget)
                                         if thinking_budget is not None else None),
                    ),
                )
                batch = resp.parsed if getattr(resp, "parsed", None) is not None else None
                batch = batch if isinstance(batch, CallBatch) else (
                    CallBatch.model_validate(batch) if batch is not None else CallBatch.model_validate_json(resp.text))
                batch._cost = usage_cost(model, resp.usage_metadata)[2]  # type: ignore[attr-defined]
                return batch
            except Exception as e:  # noqa: BLE001
                last = e
                msg = str(e)
                if _is_daily_quota(msg):
                    exhausted.add(key)
                    continue
                if not _is_retryable(msg):
                    raise
        if len(exhausted) == len(keys):
            raise QuotaExhausted(f"Dzienny limit Gemini wyczerpany ({len(keys)} kluczy): {last}")
        time.sleep(min(10 * 2 ** rnd, 60) + random.uniform(0, 5))
    if last is not None and ("429" in str(last) or "resource_exhausted" in str(last).lower()):
        raise QuotaExhausted(f"Limit Gemini: {last}")
    raise GeminiUnavailable(f"Gemini nie odpowiedzial po {max_rounds} rundach: {last}")


def normalize(batch: CallBatch, keys: list[str]) -> list[dict]:
    """Dokladnie jeden wynik na instrument z listy, w kolejnosci listy; spojnosc pol."""
    got: dict[str, InstrumentCall] = {}
    for it in batch.items:
        k = it.instrument.strip().lower()
        if k in keys and k not in got:
            got[k] = it
    out = []
    for k in keys:
        it = got.get(k)
        if it is None or it.coverage_status == "not_mentioned":
            out.append({"instrument": k, "coverage_status": "not_mentioned", "statement_type": None, "recommendation": None,
                        "short_term_view": None, "levels": [], "reason": NOT_MENTIONED})
            continue
        out.append({
            "instrument": k,
            "coverage_status": "mentioned",
            "statement_type": it.statement_type,
            "recommendation": it.recommendation or "pass",
            "short_term_view": it.short_term_view,
            "levels": [lv.model_dump() for lv in it.levels[:6] if lv.price and lv.price > 0],
            "reason": it.reason.strip() or "Instrument wspomniany bez jednoznacznej rekomendacji.",
        })
    return out


# ======================================================================= transkrypcja z linku YouTube

TRANSCRIBE_PROMPT = """Transcribe the spoken content of this video verbatim, in the original language (usually English).
- Output only the transcript text: no timestamps, no speaker labels, no headings, no commentary.
- Keep tickers, numbers and price levels exactly as spoken (e.g. "6850", "76.2k", "NVDA").
- Skip music and filler sounds. Do not summarize or shorten."""

# orientacyjne ceny za 1M tokenow (USD) do logowania kosztu
PRICES = {"gemini-2.5-flash": (0.30, 2.50), "gemini-2.5-flash-lite": (0.10, 0.40), "gemini-3-flash-preview": (0.50, 3.00),
          "gemini-3.5-flash-lite": (0.30, 2.50)}


def usage_cost(model: str, usage) -> tuple[int, int, float]:
    if usage is None:
        return 0, 0, 0.0
    inp = getattr(usage, "prompt_token_count", 0) or 0
    out = (getattr(usage, "candidates_token_count", 0) or 0) + (getattr(usage, "thoughts_token_count", 0) or 0)
    pin, pout = PRICES.get(model, (0.30, 2.50))
    return inp, out, inp / 1e6 * pin + out / 1e6 * pout


def transcribe_youtube(*, api_keys: list[str], model: str, video_url: str, fps: float = 0.05) -> tuple[str, float]:
    """Gemini sam pobiera publiczny film z YouTube (nasze IP nie ma znaczenia). Zwraca (tekst, koszt USD)."""
    from google import genai
    from google.genai import types

    keys = [k for k in api_keys if k]
    random.shuffle(keys)
    last = None
    use_thinking_cfg = True
    for rnd in range(3):
        for key in keys:
            client = genai.Client(api_key=key)
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=types.Content(parts=[
                        types.Part(file_data=types.FileData(file_uri=video_url),
                                   video_metadata=types.VideoMetadata(fps=fps)),
                        types.Part(text=TRANSCRIBE_PROMPT),
                    ]),
                    config=types.GenerateContentConfig(
                        temperature=0,
                        media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
                        max_output_tokens=65536,
                        # thinking_budget=0 odrzucany przez gemini-3.5-flash-lite (ktory i tak nie mysli przy tym zadaniu);
                        # wysylamy tylko dla modeli 2.5, gdzie wylacza platne "myslenie"
                        thinking_config=(types.ThinkingConfig(thinking_budget=0)
                                         if use_thinking_cfg and model.startswith("gemini-2.5") else None),
                    ),
                )
                inp, out, cost = usage_cost(model, resp.usage_metadata)
                print(f"    [USAGE] wejscie={inp} tok, wyjscie={out} tok, ~${cost:.4f} (cennik tekstowy; audio moze byc drozsze)", flush=True)
                text = (resp.text or "").strip()
                if len(text) < 200:
                    raise RuntimeError(f"Za krotka transkrypcja ({len(text)} znakow)")
                return text, usage_cost(model, resp.usage_metadata)[2]
            except Exception as e:  # noqa: BLE001
                last = e
                msg = str(e)
                if use_thinking_cfg and "thinking" in msg.lower() and "400" in msg:
                    use_thinking_cfg = False  # model nie przyjmuje thinking_budget=0 - ponow bez tego ustawienia
                    continue
                if _is_daily_quota(msg):
                    continue
                if not _is_retryable(msg):
                    raise
        time.sleep(min(10 * 2 ** rnd, 60))
    if last is not None and ("429" in str(last) or "resource_exhausted" in str(last).lower()):
        raise QuotaExhausted(f"Limit Gemini: {last}")
    raise GeminiUnavailable(f"Gemini nie odpowiedzial: {last}")
