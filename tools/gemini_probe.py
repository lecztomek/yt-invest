#!/usr/bin/env python3
"""Diagnostyka: ktore ustawienia wideo przyjmuje dany model Gemini. Uzywa 19-sekundowego filmu (koszt ~0)."""
import os
import sys

from google import genai
from google.genai import types

URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", 19 s
model = sys.argv[1] if len(sys.argv) > 1 else "gemini-3.5-flash-lite"
key = os.environ["GEMINI_API_KEYS"].split(",")[0].strip()
client = genai.Client(api_key=key)

variants = {
    "minimal": dict(part_meta=None, cfg={}),
    "fps=0.05": dict(part_meta=types.VideoMetadata(fps=0.05), cfg={}),
    "fps=0.1": dict(part_meta=types.VideoMetadata(fps=0.1), cfg={}),
    "fps=1": dict(part_meta=types.VideoMetadata(fps=1), cfg={}),
    "media_res LOW": dict(part_meta=None, cfg={"media_resolution": types.MediaResolution.MEDIA_RESOLUTION_LOW}),
    "thinking_budget=0": dict(part_meta=None, cfg={"thinking_config": types.ThinkingConfig(thinking_budget=0)}),
    "thinking_budget=512": dict(part_meta=None, cfg={"thinking_config": types.ThinkingConfig(thinking_budget=512)}),
    "temperature=0": dict(part_meta=None, cfg={"temperature": 0}),
    "max_out=65536": dict(part_meta=None, cfg={"max_output_tokens": 65536}),
}
print(f"model={model}")
for name, v in variants.items():
    part = types.Part(file_data=types.FileData(file_uri=URL))
    if v["part_meta"] is not None:
        part.video_metadata = v["part_meta"]
    cfg = {"max_output_tokens": 300, **v["cfg"]}
    try:
        r = client.models.generate_content(
            model=model,
            contents=types.Content(parts=[part, types.Part(text="Transcribe the speech verbatim.")]),
            config=types.GenerateContentConfig(**cfg),
        )
        u = r.usage_metadata
        details = getattr(u, "prompt_tokens_details", None)
        print(f"OK   {name:22} in={u.prompt_token_count} out={u.candidates_token_count} "
              f"think={getattr(u, 'thoughts_token_count', None)} details={details} | {(r.text or '')[:60]!r}")
    except Exception as e:  # noqa: BLE001
        print(f"FAIL {name:22} {str(e)[:160]}")
