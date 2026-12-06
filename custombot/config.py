"""Config — env vars only. No real secrets live in this repo.

Env vars (see .env.example):
- TELEGRAM_BOT_TOKEN: BotFather token for THIS bot (not BLUE FISH PRIME).
- DATABASE_URL: Postgres connection string of the existing
  BLUE FISH PRIME DB (littlematrix-db). Empty = local SQLite file.
- BOT_DB_PATH: SQLite file used when DATABASE_URL is empty
  (default: data/bot.db inside this repo). Tests point it at a
  temp file.
- WEBHOOK_URL: public base URL of this service on Render, e.g.
  https://littlematrix-custom-bot.onrender.com — the bot appends
  /telegram. Empty = polling mode (local testing).
- PORT: port Render gives the web service (default 10000).
- DEFAULT_EXPIRY_MINUTES: expiry for a user who has not chosen
  yet (default 3). Each user picks 3 or 5 after /start.
- MAX_SIGNALS_PER_HOUR: cap on signals overall (default 6).
- SIGNAL_DEDUPE_MINUTES: max 1 signal per asset per N minutes
  (default 5).
- SCAN_INTERVAL_SECONDS: scanner loop interval (default 60).
- MIN_HISTORY_FOR_CONFIDENCE: minimum past setups needed before
  a confidence % is shown (default 5).
- LOOKBACK_CANDLES: candles per asset the strategy looks at (60).
- CHART_CANDLES: candles drawn on the signal chart (30).
"""
from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
BOT_DB_PATH = Path(os.getenv("BOT_DB_PATH", str(BASE_DIR / "data" / "bot.db")))
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip().rstrip("/")
PORT = int(os.getenv("PORT", "10000"))
DEFAULT_EXPIRY_MINUTES = int(os.getenv("DEFAULT_EXPIRY_MINUTES", "3"))
MAX_SIGNALS_PER_HOUR = int(os.getenv("MAX_SIGNALS_PER_HOUR", "6"))
SIGNAL_DEDUPE_MINUTES = int(os.getenv("SIGNAL_DEDUPE_MINUTES", "5"))
SCAN_INTERVAL_SECONDS = int(os.getenv("SCAN_INTERVAL_SECONDS", "60"))
MIN_HISTORY_FOR_CONFIDENCE = int(os.getenv("MIN_HISTORY_FOR_CONFIDENCE", "5"))
LOOKBACK_CANDLES = int(os.getenv("LOOKBACK_CANDLES", "60"))
CHART_CANDLES = int(os.getenv("CHART_CANDLES", "30"))
# Backtest fallback in confidence.py reads this name.
SIGNAL_EXPIRY_MINUTES = DEFAULT_EXPIRY_MINUTES
