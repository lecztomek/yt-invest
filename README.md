# YT Invest

Pobiera transkrypcje filmów z kanałów YouTube o rynkach, analizuje je w Gemini (kup / sprzedaj dla listy
instrumentów), a potem publikuje stronę z historią rekomendacji, wykresami cen z naniesionymi sygnałami
i statystykami skuteczności.

**Strona:** https://lecztomek.github.io/yt-invest/

## Jak to działa

```
RSS kanału ─► transkrypcja (youtube-transcript-api) ─► Gemini ─► transcripts.db
                                                                    │
                       ceny z Yahoo Finance ─► export_site_data.py ─┴─► web/public/data/*.json ─► GitHub Pages
```

| Plik | Co robi |
| --- | --- |
| `pipeline.py` | Cały proces: nowe filmy z kanałów z `config.json` → transkrypcje → analiza Gemini |
| `export_site_data.py` | Pobiera ceny (cache w tabeli `prices`), liczy wynik sygnałów po 1/5/20 sesjach, zapisuje JSON-y dla strony |
| `config.json` | Kanały, instrumenty, wersja promptu, model (bez sekretów) |
| `web/` | Strona (Vite + React + lightweight-charts) |
| `.github/workflows/pipeline.yml` | 3× dziennie na self-hosted runnerze: pipeline → eksport → commit danych → deploy strony |
| `.github/workflows/deploy-site.yml` | Build i publikacja strony na GitHub Pages |
| `analyze_video_*.py`, `save_transcript.py`, `run_channel_pipeline.py` | Starsze skrypty (używane przez `pipeline.py` jako biblioteka / do eksperymentów) |

## Konfiguracja GitHub (jednorazowo)

1. **Settings → Pages → Build and deployment → Source: GitHub Actions**
2. **Settings → Secrets and variables → Actions → New repository secret**
   - `GEMINI_API_KEYS` – klucz(e) Gemini, kilka oddzielonych przecinkami (rotowane przy limitach)
3. **Self-hosted runner** (pipeline pobiera transkrypcje z Twojego komputera, bo YouTube blokuje IP serwerów GitHuba):
   - **Settings → Actions → Runners → New self-hosted runner**, wybierz system i wykonaj pokazane komendy
     (`config.sh` / `config.cmd` z tokenem). Na Windows przy konfiguracji wybierz „run as service”,
     na Linuxie: `sudo ./svc.sh install && sudo ./svc.sh start`.
   - Na komputerze potrzebny jest git (na Windows z Git Bash) — Pythona workflow zainstaluje sam.
   - **Settings → Actions → General → Fork pull request workflows**: zaznacz
     „Require approval for all outside collaborators” (repo jest publiczne).
4. **Actions → Pipeline → Run workflow** żeby uruchomić od razu.

Można podpiąć kilka komputerów (każdy rejestruje swój runner tak samo) — GitHub bierze pierwszy wolny,
a `concurrency` w workflow gwarantuje, że naraz idzie tylko jeden przebieg. Gdy wszystkie są wyłączone,
zadanie czeka w kolejce (do 24 h) i wykona się po włączeniu któregoś z nich.
Alternatywa bez runnera: w `pipeline.yml` ustaw `runs-on: ubuntu-latest` i dodaj sekret
`YT_PROXY_URL` (`http://user:pass@host:port`, proxy rezydencjalny).

## Lokalnie

```bash
pip install -r requirements.txt
export GEMINI_API_KEYS=klucz1,klucz2
python pipeline.py --export          # nowe filmy + analiza + dane strony
python export_site_data.py           # tylko odśwież ceny i dane strony

cd web && npm install && npm run dev # podgląd strony
```

## Jak liczona jest skuteczność

- Wejście = zamknięcie sesji w dniu publikacji filmu.
- Sygnał *kup* jest trafiony, gdy kurs po N sesjach jest wyżej, *sprzedaj* – gdy niżej.
- *Neutralnie* jest trafione, gdy |zmiana| < 1% (pokazywane osobno; nie wlicza się do trafności kierunkowej).
- Obligacje US 2Y/10Y liczone na kontraktach futures (cena, nie rentowność).

To nie jest porada inwestycyjna.
