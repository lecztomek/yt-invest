# YT Invest

Pobiera transkrypcje filmów z kanałów YouTube o rynkach, analizuje je w Gemini (kup / sprzedaj dla listy
instrumentów), a potem publikuje stronę z historią rekomendacji, wykresami cen z naniesionymi sygnałami
i statystykami skuteczności.

**Strona:** https://lecztomek.github.io/yt-invest/

## Jak to działa

Trzy niezależne etapy — każdy zapisuje wynik do bazy od razu, więc przerwany przebieg niczego nie traci:

```
1. Transkrypcje (Twój komputer)     RSS kanału ─► YouTube ─► D1: transcripts
2. Analiza (GitHub)                 D1: transcripts bez analizy ─► Gemini ─► D1: llm_runs + llm_recommendations
3. Strona (GitHub)                  D1 + ceny Yahoo ─► web/public/data/*.json ─► GitHub Pages
```

Baza: **Cloudflare D1** (SQLite w chmurze, 5 GB za darmo, Time Travel 7 dni) + codzienny backup do artefaktu GitHuba.

| Plik | Co robi |
| --- | --- |
| `pipeline.py` | Etapy: `transcripts`, `analyze`, `export` oraz `backup` / `restore` / `migrate-sqlite` |
| `db.py` | Dostęp do bazy: Cloudflare D1 przez HTTP API albo lokalny SQLite (`DB_PATH`) |
| `export_site_data.py` | Ceny z Yahoo, wynik sygnałów po 1/5/20 sesjach, JSON-y dla strony |
| `config.json` | Kanały, instrumenty, prompt, model, limity pobierania (bez sekretów) |
| `ci_run.py` | Uruchamia etap na self-hosted runnerze (Windows bez PowerShella/basha) |
| `web/` | Strona (Vite + React + lightweight-charts) |
| `.github/workflows/transcripts.yml` | Etap 1 co 3 h na Twoim komputerze |
| `.github/workflows/process.yml` | Etapy 2–3 po każdych transkrypcjach + 3× dziennie, potem deploy |
| `.github/workflows/backup.yml` | Codzienny zrzut bazy (90 dni) |
| `analyze_video_*.py`, `prompts/` | Wywołanie Gemini i prompty (używane przez `pipeline.py`); reszta to stare eksperymenty |

## Konfiguracja (jednorazowo)

**Cloudflare D1**
1. dash.cloudflare.com → **Storage & Databases → D1 → Create database** (np. `yt-invest`). Skopiuj *Database ID*.
2. **Account ID** jest na stronie głównej konta (prawa kolumna) albo w adresie URL panelu.
3. **My Profile → API Tokens → Create Token → Custom token**, uprawnienie *Account → D1 → Edit*.

**GitHub → Settings → Secrets and variables → Actions**
- `CF_API_TOKEN`, `CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`
- `GEMINI_API_KEYS` – klucz(e) Gemini, kilka oddzielonych przecinkami

**GitHub → Settings → Pages → Source: GitHub Actions**

**Self-hosted runner** (YouTube blokuje transkrypcje z IP serwerów GitHuba):
- **Settings → Actions → Runners → New self-hosted runner**, wykonaj pokazane komendy, zainstaluj jako usługę.
- Na komputerze: Python ≥ 3.10 i git. Można podpiąć kilka komputerów — GitHub bierze pierwszy wolny.
- **Settings → Actions → General → Fork pull request workflows**: „Require approval for all outside collaborators”.

**Backfill historii:** Actions → *1. Transkrypcje* → Run workflow z `limit` np. 100. Pobierze do `max_new`
filmów na przebieg (z przerwami), kolejne przebiegi co 3 h dokończą resztę.

## Lokalnie

```bash
pip install -r requirements.txt
export CF_API_TOKEN=... CF_ACCOUNT_ID=... CF_D1_DATABASE_ID=...   # albo: export DB_PATH=lokalna.db
export GEMINI_API_KEYS=klucz1,klucz2
python pipeline.py transcripts --max-new 3
python pipeline.py analyze
python pipeline.py export
cd web && npm install && npm run dev
```

## Jak liczona jest skuteczność

- Wejście = zamknięcie sesji w dniu publikacji filmu.
- Sygnał *kup* jest trafiony, gdy kurs po N sesjach jest wyżej, *sprzedaj* – gdy niżej.
- *Neutralnie* jest trafione, gdy |zmiana| < 1% (pokazywane osobno; nie wlicza się do trafności kierunkowej).
- Obligacje US 2Y/10Y liczone na kontraktach futures (cena, nie rentowność).

To nie jest porada inwestycyjna.
