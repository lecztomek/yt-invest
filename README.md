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
| `.github/workflows/pipeline.yml` | 3× dziennie: pipeline → eksport → commit danych → deploy strony |
| `.github/workflows/deploy-site.yml` | Build i publikacja strony na GitHub Pages |
| `analyze_video_*.py`, `save_transcript.py`, `run_channel_pipeline.py` | Starsze skrypty (używane przez `pipeline.py` jako biblioteka / do eksperymentów) |

## Konfiguracja GitHub (jednorazowo)

1. **Settings → Pages → Build and deployment → Source: GitHub Actions**
2. **Settings → Secrets and variables → Actions → New repository secret**
   - `GEMINI_API_KEYS` – klucz(e) Gemini, kilka oddzielonych przecinkami (rotowane przy limitach)
   - `YT_PROXY_URL` *(opcjonalnie, ale w praktyce potrzebne)* – `http://user:pass@host:port`.
     YouTube blokuje pobieranie transkrypcji z IP serwerowni (w tym GitHub Actions). Potrzebny jest
     proxy rezydencjalny (np. Webshare „Residential”).
3. **Actions → Pipeline → Run workflow** żeby uruchomić od razu.

Alternatywa bez proxy: uruchamiaj `pipeline.py` lokalnie (z domowego IP) i pushuj `transcripts.db`,
albo podepnij swój komputer jako *self-hosted runner* i zmień `runs-on` w `pipeline.yml`.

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
