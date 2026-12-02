#!/usr/bin/env python3
import argparse
import json
import re
import sys
from urllib.parse import parse_qs, urlparse

from youtube_transcript_api import YouTubeTranscriptApi


def extract_video_id(url: str) -> str:
    """
    Obsługuje m.in.:
    - https://www.youtube.com/watch?v=VIDEO_ID
    - https://youtu.be/VIDEO_ID
    - https://www.youtube.com/shorts/VIDEO_ID
    - https://www.youtube.com/embed/VIDEO_ID
    """
    parsed = urlparse(url)

    # youtu.be/<id>
    if parsed.netloc in {"youtu.be", "www.youtu.be"}:
        video_id = parsed.path.strip("/").split("/")[0]
        if video_id:
            return video_id

    # youtube.com/watch?v=<id>
    if "youtube.com" in parsed.netloc or "m.youtube.com" in parsed.netloc:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]

        # /shorts/<id>, /embed/<id>, /live/<id>
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            return parts[1]

    # fallback regex
    match = re.search(r"(?:v=|\/)([A-Za-z0-9_-]{11})(?:[?&\/]|$)", url)
    if match:
        return match.group(1)

    raise ValueError("Nie udało się wyciągnąć video_id z URL.")


def main():
    parser = argparse.ArgumentParser(description="Pobierz transkrypcję z YouTube z podanego URL.")
    parser.add_argument("url", help="Pełny URL filmu YouTube")
    parser.add_argument(
        "--languages",
        nargs="+",
        default=["pl", "en"],
        help="Priorytet języków, np. --languages pl en"
    )
    parser.add_argument(
        "--json-out",
        help="Opcjonalna ścieżka do zapisu segmentów JSON"
    )
    parser.add_argument(
        "--text-out",
        help="Opcjonalna ścieżka do zapisu czystego tekstu"
    )
    args = parser.parse_args()

    try:
        video_id = extract_video_id(args.url)
        api = YouTubeTranscriptApi()
        transcript = api.fetch(video_id, languages=args.languages)

        raw = transcript.to_raw_data()
        plain_text = " ".join(chunk["text"].strip() for chunk in raw if chunk["text"].strip())

        print(f"video_id: {video_id}")
        print(f"language: {transcript.language} ({transcript.language_code})")
        print(f"is_generated: {transcript.is_generated}")
        print("-" * 80)
        print(plain_text[:4000])  # podgląd
        if len(plain_text) > 4000:
            print("\n...[ucięto podgląd]...")

        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "video_id": video_id,
                        "language": transcript.language,
                        "language_code": transcript.language_code,
                        "is_generated": transcript.is_generated,
                        "segments": raw,
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )

        if args.text_out:
            with open(args.text_out, "w", encoding="utf-8") as f:
                f.write(plain_text)

    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()