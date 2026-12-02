#!/usr/bin/env python3
import argparse
import os
import subprocess
import sys
import time
from typing import List, Optional

import yt_dlp


def normalize_channel_url(url: str) -> str:
    url = url.strip()
    if "/videos" not in url:
        if url.endswith("/"):
            url = url[:-1]
        url = url + "/videos"
    return url


def fetch_video_urls(channel_url: str, limit: int) -> List[str]:
    normalized_url = normalize_channel_url(channel_url)

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "playlistend": limit,
        "skip_download": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(normalized_url, download=False)

    entries = info.get("entries", []) or []
    video_urls = []

    for entry in entries:
        video_id = entry.get("id")
        webpage_url = entry.get("url")

        if video_id:
            video_urls.append(f"https://www.youtube.com/watch?v={video_id}")
        elif webpage_url and "watch?v=" in webpage_url:
            video_urls.append(webpage_url)

    return video_urls


def extract_video_id(url: str) -> Optional[str]:
    marker = "watch?v="
    if marker in url:
        value = url.split(marker, 1)[1]
        value = value.split("&", 1)[0]
        if value:
            return value
    return None


def run_command(cmd: List[str], cwd: Optional[str] = None) -> int:
    print("[RUN] {}".format(" ".join(cmd)))
    completed = subprocess.run(cmd, cwd=cwd)
    return completed.returncode


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run transcript save + Groq analysis for newest videos on a YouTube channel."
    )
    parser.add_argument(
        "channel_url",
        help="Channel URL, e.g. https://www.youtube.com/@fxevolutionvideo",
    )
    parser.add_argument("--limit", type=int, default=10, help="How many newest videos to process")
    parser.add_argument("--db", default="transcripts.db", help="Path to SQLite DB")
    parser.add_argument("--config", default="llm_config_groq.json", help="Path to Groq config JSON")
    parser.add_argument("--save-script", default="save_transcript.py", help="Path to save_transcript.py")
    parser.add_argument("--analyze-script", default="analyze_video_groq2.py", help="Path to analyze_video_groq.py")
    parser.add_argument("--cwd", default=".", help="Working directory for child scripts")
    parser.add_argument("--sleep-between-videos", type=float, default=8.0, help="Seconds to sleep after each successful video")
    args = parser.parse_args()

    python_exec = sys.executable
    cwd = os.path.abspath(args.cwd)

    try:
        video_urls = fetch_video_urls(args.channel_url, args.limit)

        if not video_urls:
            print("[ERROR] No videos found on channel.")
            return 1

        print("[INFO] Found {} videos to process".format(len(video_urls)))

        success_count = 0
        fail_count = 0

        for idx, video_url in enumerate(video_urls, start=1):
            print("\n[INFO] Processing {}/{}: {}".format(idx, len(video_urls), video_url))

            save_cmd = [
                python_exec,
                args.save_script,
                video_url,
                "--db",
                args.db,
            ]
            save_rc = run_command(save_cmd, cwd=cwd)

            if save_rc != 0:
                print("[WARN] save_transcript failed for {}".format(video_url))
                fail_count += 1
                continue

            video_id = extract_video_id(video_url)
            if not video_id:
                print("[WARN] Could not extract video_id from URL: {}".format(video_url))
                fail_count += 1
                continue

            analyze_cmd = [
                python_exec,
                args.analyze_script,
                "--db",
                args.db,
                "--config",
                args.config,
                "--",
                video_id,
            ]
            analyze_rc = run_command(analyze_cmd, cwd=cwd)

            if analyze_rc != 0:
                print("[WARN] analyze_video_groq failed for {}".format(video_id))
                fail_count += 1
                continue

            success_count += 1

            if args.sleep_between_videos > 0:
                print("[INFO] Sleeping {:.1f}s before next video".format(args.sleep_between_videos))
                time.sleep(args.sleep_between_videos)

        print("\n[DONE] success={}, failed={}".format(success_count, fail_count))
        return 0 if success_count > 0 else 1

    except Exception as e:
        print("[ERROR] {}".format(e))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())