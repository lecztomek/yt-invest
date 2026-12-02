#!/usr/bin/env python3
"""Krok CI dla self-hosted runnera (Windows/Linux/macOS), bez zaleznosci od bash/PowerShell.

1. tworzy (raz) wirtualne srodowisko poza repo i instaluje requirements.txt
2. uruchamia pipeline.py (blad nie przerywa - np. YouTube moze chwilowo blokowac)
3. uruchamia export_site_data.py (ceny + dane strony)
4. commituje i pushuje transcripts.db oraz web/public/data na main

Uzycie (w workflow): python ci_run.py --limit 10
"""
import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(cmd: list[str], check: bool = True) -> int:
    print("+ " + " ".join(cmd), flush=True)
    rc = subprocess.run(cmd, cwd=ROOT).returncode
    if check and rc != 0:
        sys.exit(rc)
    return rc


def venv_python() -> str:
    base = os.environ.get("RUNNER_TOOL_CACHE") or str(Path.home())
    venv = Path(base) / "yt-invest-venv"
    py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists():
        run([sys.executable, "-m", "venv", str(venv)])
    run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"])
    run([str(py), "-m", "pip", "install", "-q", "-r", "requirements.txt"])
    return str(py)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", default="10")
    ap.add_argument("--no-push", action="store_true")
    args = ap.parse_args()

    if sys.version_info < (3, 10):
        print(f"::error::Potrzebny Python >= 3.10, jest {sys.version}")
        return 1
    os.environ["PYTHONIOENCODING"] = "utf-8"

    py = venv_python()

    rc = run([py, "pipeline.py", "--limit", str(args.limit)], check=False)
    if rc != 0:
        print(f"::warning::pipeline.py zakonczyl sie kodem {rc} (3 = YouTube blokuje IP). Kontynuuje eksport.")

    # eksport moze pasc (np. chwilowy problem z cenami) - baze z nowymi analizami i tak zapisujemy
    export_rc = run([py, "export_site_data.py"], check=False)
    if export_rc != 0:
        print(f"::error::export_site_data.py zakonczyl sie kodem {export_rc}")

    if args.no_push:
        return export_rc
    run(["git", "config", "user.name", "github-actions[bot]"])
    run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"])
    run(["git", "add", "transcripts.db", "web/public/data"])
    if run(["git", "diff", "--cached", "--quiet"], check=False) == 0:
        print("Brak zmian w danych")
        return export_rc
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    run(["git", "commit", "-q", "-m", f"data: aktualizacja {stamp}"])
    run(["git", "pull", "--rebase", "-q", "origin", "main"])
    run(["git", "push", "-q", "origin", "HEAD:main"])
    return export_rc


if __name__ == "__main__":
    raise SystemExit(main())
