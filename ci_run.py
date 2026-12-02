#!/usr/bin/env python3
"""Uruchamia `pipeline.py <argumenty>` na self-hosted runnerze (Windows/Linux/macOS) bez bash/PowerShell.

Tworzy (raz) wirtualne srodowisko poza repo, instaluje requirements.txt i odpala pipeline.
Kod wyjscia 3 (YouTube chwilowo blokuje IP) nie jest traktowany jako blad - sprobujemy w nastepnym przebiegu.

    python ci_run.py transcripts --limit 15
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(cmd: list[str]) -> int:
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


def main() -> int:
    if sys.version_info < (3, 10):
        print(f"::error::Potrzebny Python >= 3.10, jest {sys.version}")
        return 1
    os.environ["PYTHONIOENCODING"] = "utf-8"
    venv = Path(os.environ.get("RUNNER_TOOL_CACHE") or Path.home()) / "yt-invest-venv"
    py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists() and run([sys.executable, "-m", "venv", str(venv)]):
        return 1
    if run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"]) or \
            run([str(py), "-m", "pip", "install", "-q", "-r", "requirements.txt"]):
        return 1
    rc = run([str(py), "pipeline.py", *sys.argv[1:]])
    if rc == 3:
        print("::warning::YouTube chwilowo blokuje pobieranie z tego IP - sprobuje w nastepnym przebiegu.")
        return 0
    return rc


if __name__ == "__main__":
    sys.exit(main())
