"""Entry point — python-telegram-bot v22.

- WEBHOOK_URL set (Render): webhook mode, listens on $PORT.
- WEBHOOK_URL empty (local): polling mode.
- Two background jobs every SCAN_INTERVAL_SECONDS (60 s):
  scanner (new signals, chart photo + caption) and resolver
  (WIN/LOSS + MTG1 results).

DB-only: no Quotex login anywhere in this bot.
"""
from __future__ import annotations

import io
import logging

from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes)

from . import config, handlers, scanner
from .database import get_db

logging.basicConfig(
    format="%(asctime)s %(name)s %(levelname)s: %(message)s",
    level=logging.INFO)
logger = logging.getLogger("littlematrix_custom_bot.main")


async def _scan_job(context: ContextTypes.DEFAULT_TYPE):
    """Send new signals (photo + caption) to their users."""
    db = get_db()
    try:
        items = scanner.scan_once(db)
    except Exception as exc:
        logger.exception("scan job failed: %s", exc)
        return
    for item in items:
        for chat_id in item["chat_ids"]:
            try:
                await context.bot.send_photo(
                    chat_id=chat_id,
                    photo=io.BytesIO(item["png"]),
                    caption=item["caption"])
            except Exception as exc:
                logger.warning("send signal to %s failed: %s", chat_id, exc)


async def _resolve_job(context: ContextTypes.DEFAULT_TYPE):
    """Send WIN/LOSS (+MTG1) results to the users who got the signal."""
    db = get_db()
    try:
        items = scanner.resolve_pending(db)
    except Exception as exc:
        logger.exception("resolve job failed: %s", exc)
        return
    for item in items:
        for chat_id in item["chat_ids"]:
            try:
                await context.bot.send_message(chat_id=chat_id,
                                               text=item["text"])
            except Exception as exc:
                logger.warning("send result to %s failed: %s", chat_id, exc)


def build_application():
    if not config.TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    get_db()  # creates bot tables (only if missing); candles read-only
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", handlers.start))
    app.add_handler(CommandHandler("expiry", handlers.expiry_command))
    app.add_handler(CommandHandler("status", handlers.status_command))
    app.add_handler(CommandHandler("stop", handlers.stop_command))
    app.add_handler(CommandHandler("resume", handlers.resume_command))
    app.add_handler(CallbackQueryHandler(handlers.on_button))
    jq = app.job_queue
    jq.run_repeating(_scan_job, interval=config.SCAN_INTERVAL_SECONDS,
                     first=15, name="scan")
    jq.run_repeating(_resolve_job, interval=config.SCAN_INTERVAL_SECONDS,
                     first=20, name="resolve")
    return app


def main():
    app = build_application()
    if config.WEBHOOK_URL:
        webhook_url = config.WEBHOOK_URL + "/telegram"
        logger.info("webhook mode: %s (port %d)",
                    webhook_url, config.PORT)
        app.run_webhook(listen="0.0.0.0", port=config.PORT,
                        url_path="telegram", webhook_url=webhook_url)
    else:
        logger.info("polling mode (local testing)")
        app.run_polling()


if __name__ == "__main__":
    main()
