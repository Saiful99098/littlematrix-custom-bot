"""Telegram handlers — /start + expiry choice + status + on/off.

Flow (confirmed by the owner 2026-12-06): AFTER /start the bot asks
the user to choose — a 3-minute trade or a 5-minute trade — with
two buttons. The choice is saved per user; every Auto Live signal
for that user uses their chosen expiry. /expiry (or the dashboard
button) changes it later. Default is 3 until the user chooses.

The name "the owner" must NOT appear anywhere in this bot.
"""
from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from . import scanner
from .database import get_db

logger = logging.getLogger("littlematrix_custom_bot.handlers")

WELCOME = (
    "💎 <b>LittleMatrix — Custom Strategy Signal Bot</b> 💎\n\n"
    "Auto Live signal — POI / displacement / BOS / big wick strategy, "
    "1-min candles theke, tomar database theke.\n\n"
    "Shuru korar age ekta choice dao 👇"
)

EXPIRY_QUESTION = (
    "⏱️ <b>Tumi koto minute-er trade nite chao?</b>\n\n"
    "3 মিনিট নাকি 5 মিনিট — ekta bacho. "
    "Signal ar result ei expiry diyei asbe."
)


def expiry_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("3 মিনিট (3 min)", callback_data="expiry:3"),
         InlineKeyboardButton("5 মিনিট (5 min)", callback_data="expiry:5")],
    ])


def dashboard_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Expiry বদলান", callback_data="menu:expiry"),
         InlineKeyboardButton("📊 Status", callback_data="menu:status")],
        [InlineKeyboardButton("⏸️ Auto Live বন্ধ", callback_data="menu:stop"),
         InlineKeyboardButton("▶️ Auto Live চালু", callback_data="menu:resume")],
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Register the user, then ASK the expiry choice."""
    user = update.effective_user
    db = get_db()
    db.upsert_user(user.id, update.effective_chat.id,
                   user.username or "")
    await update.message.reply_text(WELCOME, parse_mode="HTML")
    await update.message.reply_text(EXPIRY_QUESTION, parse_mode="HTML",
                                    reply_markup=expiry_keyboard())


async def expiry_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show the expiry choice again (change it later)."""
    user = update.effective_user
    db = get_db()
    db.upsert_user(user.id, update.effective_chat.id,
                   user.username or "")
    await update.message.reply_text(EXPIRY_QUESTION, parse_mode="HTML",
                                    reply_markup=expiry_keyboard())


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(_status_text(update.effective_user.id),
                                    parse_mode="HTML",
                                    reply_markup=dashboard_keyboard())


def _status_text(user_id):
    db = get_db()
    user = db.get_user(user_id)
    if user is None:
        return "Tumi ekhono register hao nai — /start dao."
    last = scanner.LAST_SCAN
    return (
        "📊 <b>Status</b>\n\n"
        f"Expiry: <b>{user['expiry_minutes']} মিনিট</b>\n\n"
        f"Auto Live: <b>{'চালু ✅' if user['auto_live'] else 'বন্ধ ⏸️'}</b>\n\n"
        f"Last scan: {last['at'] or '—'}\n\n"
        f"Assets scanned: {last['assets']}\n\n"
        f"Signals today: {db.count_signals_today()}"
    )


async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = get_db()
    db.upsert_user(update.effective_user.id, update.effective_chat.id,
                   update.effective_user.username or "")
    db.set_auto_live(update.effective_user.id, False)
    await update.message.reply_text(
        "⏸️ Auto Live <b>বন্ধ</b> hoye geche. Chalate /resume dao.",
        parse_mode="HTML", reply_markup=dashboard_keyboard())


async def resume_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = get_db()
    db.upsert_user(update.effective_user.id, update.effective_chat.id,
                   update.effective_user.username or "")
    db.set_auto_live(update.effective_user.id, True)
    await update.message.reply_text(
        "▶️ Auto Live <b>চালু</b> hoye geche. Signal aslei pathano hobe.",
        parse_mode="HTML", reply_markup=dashboard_keyboard())


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline button taps: expiry choice + dashboard."""
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    user = update.effective_user
    db = get_db()
    db.upsert_user(user.id, update.effective_chat.id,
                   user.username or "")
    if data.startswith("expiry:"):
        expiry = int(data.split(":", 1)[1])
        db.set_expiry(user.id, expiry)
        db.set_auto_live(user.id, True)
        await query.edit_message_text(
            f"✅ Done! Tomar trade <b>{expiry} মিনিটের</b> hobe.\n\n"
            "Auto Live চালু ache — signal aslei chart shoho pathano hobe.",
            parse_mode="HTML", reply_markup=dashboard_keyboard())
    elif data == "menu:expiry":
        await query.edit_message_text(EXPIRY_QUESTION, parse_mode="HTML",
                                      reply_markup=expiry_keyboard())
    elif data == "menu:status":
        await query.edit_message_text(_status_text(user.id),
                                      parse_mode="HTML",
                                      reply_markup=dashboard_keyboard())
    elif data == "menu:stop":
        db.set_auto_live(user.id, False)
        await query.edit_message_text(
            "⏸️ Auto Live <b>বন্ধ</b> hoye geche.",
            parse_mode="HTML", reply_markup=dashboard_keyboard())
    elif data == "menu:resume":
        db.set_auto_live(user.id, True)
        await query.edit_message_text(
            "▶️ Auto Live <b>চালু</b> hoye geche.",
            parse_mode="HTML", reply_markup=dashboard_keyboard())
