"""Warstwa bazy danych: Cloudflare D1 (produkcja) albo lokalny plik SQLite (testy / praca offline).

Oba backendy maja ten sam interfejs i ten sam SQL (D1 to SQLite):
    db.query(sql, params) -> list[dict]
    db.execute(sql, params) -> None
    db.insert_many(table, columns, rows, on_conflict="REPLACE")

Wybor backendu (zmienne srodowiskowe):
    CF_API_TOKEN, CF_ACCOUNT_ID, CF_D1_DATABASE_ID  -> Cloudflare D1 przez HTTP API
    DB_PATH=sciezka.db                               -> lokalny SQLite (ma pierwszenstwo, gdy ustawiony)
"""
from __future__ import annotations

import os
import sqlite3
import time
from typing import Any, Iterable, Sequence

import requests

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS transcripts (
        youtube_video_id TEXT PRIMARY KEY,
        channel_name TEXT NOT NULL,
        title TEXT,
        published_at TEXT,
        transcript_text TEXT NOT NULL,
        language_code TEXT,
        language_name TEXT,
        is_generated INTEGER NOT NULL DEFAULT 0,
        video_url TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_transcripts_published_at ON transcripts(published_at)",
    # Jeden wiersz = jedna zakonczona analiza filmu (pelna odpowiedz modelu raz, nie 14x).
    # Istnienie wiersza oznacza, ze rekomendacje dla (film, provider, prompt) sa kompletne.
    """CREATE TABLE IF NOT EXISTS llm_runs (
        youtube_video_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        provider_model TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        raw_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (youtube_video_id, provider, prompt_version)
    )""",
    """CREATE TABLE IF NOT EXISTS llm_recommendations (
        youtube_video_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        provider_model TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        instrument TEXT NOT NULL,
        coverage_status TEXT NOT NULL CHECK (coverage_status IN ('mentioned', 'not_mentioned')),
        recommendation TEXT CHECK (
            recommendation IN ('strong_buy', 'weak_buy', 'pass', 'weak_sell', 'strong_sell')
            OR recommendation IS NULL
        ),
        reason TEXT NOT NULL,
        channel_name TEXT NOT NULL,
        published_at TEXT,
        created_at TEXT NOT NULL,
        short_term_view TEXT,
        levels_json TEXT,
        statement_type TEXT,
        PRIMARY KEY (youtube_video_id, provider, prompt_version, instrument)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_llm_rec_instrument ON llm_recommendations(instrument, prompt_version)",
    """CREATE TABLE IF NOT EXISTS pipeline_failures (
        youtube_video_id TEXT PRIMARY KEY,
        stage TEXT NOT NULL,
        error TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 1,
        last_attempt_at TEXT NOT NULL
    )""",
]

SCHEMA.append(
    """CREATE TABLE IF NOT EXISTS pipeline_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stage TEXT NOT NULL,
        finished_at TEXT NOT NULL,
        ok INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        pending INTEGER,
        cost_usd REAL,
        note TEXT,
        run_url TEXT
    )"""
)

TABLES = ["transcripts", "llm_runs", "llm_recommendations", "pipeline_failures", "pipeline_log"]


class BaseDB:
    max_params = 100  # limit D1 na liczbe parametrow w jednym zapytaniu

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        raise NotImplementedError

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        self.query(sql, params)

    def init_schema(self) -> None:
        for stmt in SCHEMA:
            self.execute(stmt)
        # migracje kolumn dodanych pozniej (ALTER na istniejacej tabeli)
        try:
            cols = {r["name"] for r in self.query("PRAGMA table_info(llm_recommendations)")}
        except Exception:  # noqa: BLE001 - gdyby PRAGMA bylo niedostepne, probujemy ALTER na slepo
            cols = set()
        for col in ("short_term_view", "levels_json", "statement_type"):
            if col not in cols:
                try:
                    self.execute(f"ALTER TABLE llm_recommendations ADD COLUMN {col} TEXT")
                except Exception as e:  # noqa: BLE001
                    if "duplicate column" not in str(e).lower():
                        raise

    def insert_many(
        self, table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]], on_conflict: str = "REPLACE"
    ) -> int:
        rows = list(rows)
        per_stmt = max(1, self.max_params // len(columns))
        cols = ", ".join(columns)
        one = "(" + ", ".join("?" * len(columns)) + ")"
        for i in range(0, len(rows), per_stmt):
            chunk = rows[i : i + per_stmt]
            sql = f"INSERT OR {on_conflict} INTO {table} ({cols}) VALUES " + ", ".join([one] * len(chunk))
            self.execute(sql, [v for r in chunk for v in r])
        return len(rows)


class SQLiteDB(BaseDB):
    max_params = 999

    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        cur = self.conn.execute(sql, list(params))
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        self.conn.commit()
        return rows

    def __repr__(self) -> str:
        return f"SQLite({self.path})"


class D1DB(BaseDB):
    API = "https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db}/query"

    def __init__(self, account_id: str, database_id: str, api_token: str):
        self.url = self.API.format(account=account_id, db=database_id)
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"})

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        last = None
        for attempt in range(6):
            try:
                r = self.session.post(self.url, json={"sql": sql, "params": list(params)}, timeout=60)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"D1 HTTP {r.status_code}: {r.text[:300]}")
                data = r.json()
                if not data.get("success"):
                    # bledy SQL nie sa przejsciowe - nie ponawiamy
                    raise D1Error(f"D1: {data.get('errors')} | SQL: {sql[:200]}")
                results = data.get("result") or []
                return results[-1].get("results", []) if results else []
            except D1Error:
                raise
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(min(2 ** attempt, 30))
        raise RuntimeError(f"D1 niedostepne po ponowieniach: {last}")

    def __repr__(self) -> str:
        return "CloudflareD1"


class D1Error(RuntimeError):
    pass


def connect() -> BaseDB:
    path = os.environ.get("DB_PATH")
    if path:
        return SQLiteDB(path)
    token = os.environ.get("CF_API_TOKEN")
    account = os.environ.get("CF_ACCOUNT_ID")
    database = os.environ.get("CF_D1_DATABASE_ID")
    if token and account and database:
        return D1DB(account, database, token)
    raise RuntimeError(
        "Brak konfiguracji bazy: ustaw CF_API_TOKEN, CF_ACCOUNT_ID, CF_D1_DATABASE_ID (Cloudflare D1) "
        "albo DB_PATH=plik.db (lokalny SQLite)."
    )
