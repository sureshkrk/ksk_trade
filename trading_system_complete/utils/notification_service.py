"""
Notification Service
====================
Unified notification dispatcher for trade alerts and system events.

Priority order:
  1. Telegram (near-instant, preferred for trade alerts)
  2. Email    (fallback when Telegram not configured)
  3. Log only (always)

Configure in .env:
  ENABLE_TELEGRAM_ALERTS=true
  TELEGRAM_BOT_TOKEN=<bot_token>
  TELEGRAM_CHAT_ID=<chat_id>

  ENABLE_EMAIL_ALERTS=true
  EMAIL_FROM=<your@gmail.com>
  EMAIL_PASSWORD=<app_password>
  EMAIL_TO=<recipient@gmail.com>

Usage:
    from utils.notification_service import notify
    notify.trade_open("BUY", 24500.0, 24400.0, 24650.0, 75, 72)
    notify.trade_close("BUY", 24500.0, 24600.0, 7500.0, "TARGET_HIT")
    notify.send("Custom message", title="Alert")
"""

import os
import threading
from datetime import datetime
from loguru import logger

try:
    import requests as _req
    _REQUESTS_OK = True
except ImportError:
    _REQUESTS_OK = False


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _telegram_send(token: str, chat_id: str, text: str) -> bool:
    """Send a message via Telegram Bot API."""
    if not _REQUESTS_OK:
        return False
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        resp = _req.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"}, timeout=8)
        if resp.status_code == 200:
            return True
        logger.warning(f"Telegram API error {resp.status_code}: {resp.text[:200]}")
        return False
    except Exception as e:
        logger.debug(f"Telegram send error: {e}")
        return False


def _email_send(subject: str, body: str) -> bool:
    """Send email using the existing EmailSender utility."""
    try:
        from utils.email_sender import EmailSender
        sender = EmailSender()
        if not sender.enabled:
            return False
        to_email = os.getenv("EMAIL_TO") or os.getenv("EMAIL_FROM", "")
        if not to_email:
            return False
        return sender.send_email(to_email=to_email, subject=subject, body_text=body)
    except Exception as e:
        logger.debug(f"Email send error: {e}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Notification Service
# ─────────────────────────────────────────────────────────────────────────────

class _NotificationService:
    """
    All public methods are fire-and-forget (background thread).
    Never blocks the caller.
    """

    def __init__(self):
        self._tg_token   = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self._tg_chat    = os.getenv("TELEGRAM_CHAT_ID", "")
        self._tg_enabled = os.getenv("ENABLE_TELEGRAM_ALERTS", "false").lower() == "true"
        self._em_enabled = os.getenv("ENABLE_EMAIL_ALERTS", "false").lower() == "true"

    def _reload(self):
        """Pick up any env changes (called after credentials are saved)."""
        self._tg_token   = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self._tg_chat    = os.getenv("TELEGRAM_CHAT_ID", "")
        self._tg_enabled = os.getenv("ENABLE_TELEGRAM_ALERTS", "false").lower() == "true"
        self._em_enabled = os.getenv("ENABLE_EMAIL_ALERTS", "false").lower() == "true"

    # ── Dispatching ──────────────────────────────────────────────────────────

    def _dispatch(self, subject: str, body: str):
        """Try Telegram first, fall back to email.  Runs in a daemon thread."""
        def _run():
            try:
                sent = False
                if self._tg_enabled and self._tg_token and self._tg_chat:
                    msg = f"<b>{subject}</b>\n{body}"
                    sent = _telegram_send(self._tg_token, self._tg_chat, msg)
                if not sent and self._em_enabled:
                    _email_send(subject, body)
            except Exception as e:
                logger.debug(f"NotificationService._dispatch: {e}")
        threading.Thread(target=_run, daemon=True, name="notify").start()

    # ── Public helpers ───────────────────────────────────────────────────────

    def send(self, message: str, title: str = "Trading System Alert"):
        """Generic notification."""
        logger.info(f"[NOTIFY] {title}: {message}")
        self._dispatch(title, message)

    def trade_open(
        self,
        direction: str,
        entry_price: float,
        sl: float,
        target: float,
        qty: int,
        confidence: float,
        mode: str = "PAPER",
        tier: str = "",
    ):
        """Notification when a trade is opened."""
        emoji = "🟢" if direction == "BUY" else "🔴"
        subject = f"{emoji} {mode} {direction} OPENED — NIFTY"
        body = (
            f"Direction:  {direction}\n"
            f"Entry:      ₹{entry_price:,.2f}\n"
            f"Stop-Loss:  ₹{sl:,.2f}\n"
            f"Target:     ₹{target:,.2f}\n"
            f"Qty:        {qty} units\n"
            f"Confidence: {confidence:.0f}%\n"
            f"Tier:       {tier}\n"
            f"Mode:       {mode}\n"
            f"Time:       {datetime.now().strftime('%H:%M:%S IST')}"
        )
        logger.info(f"[TRADE OPEN] {direction} @ {entry_price} SL={sl} TGT={target} conf={confidence}%")
        self._dispatch(subject, body)

    def trade_close(
        self,
        direction: str,
        entry_price: float,
        exit_price: float,
        pnl_rs: float,
        reason: str,
        mode: str = "PAPER",
    ):
        """Notification when a trade is closed."""
        emoji = "✅" if pnl_rs >= 0 else "❌"
        subject = f"{emoji} {mode} {direction} CLOSED — ₹{pnl_rs:+,.0f}"
        sign = "+" if pnl_rs >= 0 else ""
        body = (
            f"Direction:  {direction}\n"
            f"Entry:      ₹{entry_price:,.2f}\n"
            f"Exit:       ₹{exit_price:,.2f}\n"
            f"P&L:        {sign}₹{abs(pnl_rs):,.0f}\n"
            f"Reason:     {reason}\n"
            f"Mode:       {mode}\n"
            f"Time:       {datetime.now().strftime('%H:%M:%S IST')}"
        )
        logger.info(f"[TRADE CLOSE] {direction} {entry_price}→{exit_price} P&L={sign}₹{abs(pnl_rs):,.0f} ({reason})")
        self._dispatch(subject, body)

    def daily_summary(
        self,
        total_trades: int,
        wins: int,
        losses: int,
        total_pnl: float,
        mode: str = "PAPER",
    ):
        """End-of-day summary notification."""
        win_rate = (wins / total_trades * 100) if total_trades else 0
        emoji = "🟢" if total_pnl >= 0 else "🔴"
        subject = f"{emoji} Daily {mode} Trading Summary"
        body = (
            f"Trades:     {total_trades}\n"
            f"Wins:       {wins}\n"
            f"Losses:     {losses}\n"
            f"Win Rate:   {win_rate:.1f}%\n"
            f"Total P&L:  {'+'if total_pnl>=0 else ''}₹{abs(total_pnl):,.0f}\n"
            f"Date:       {datetime.now().strftime('%d %b %Y')}"
        )
        self._dispatch(subject, body)

    def system_alert(self, message: str):
        """System/error alert."""
        logger.warning(f"[SYSTEM ALERT] {message}")
        self._dispatch("⚠️ Trading System Alert", message)

    def zerodha_connected(self, user_id: str):
        """Zerodha session established."""
        msg = f"Zerodha account {user_id} connected successfully at {datetime.now().strftime('%H:%M:%S')}"
        self.send(msg, title="🔗 Zerodha Connected")

    def zerodha_disconnected(self):
        """Zerodha session lost."""
        self.send("Zerodha access token expired — please reconnect", title="⚠️ Zerodha Disconnected")

    # ── Status ───────────────────────────────────────────────────────────────

    def status(self) -> dict:
        self._reload()
        return {
            "telegram_enabled": self._tg_enabled,
            "telegram_configured": bool(self._tg_token and self._tg_chat),
            "email_enabled": self._em_enabled,
        }


# ── Public singleton ──────────────────────────────────────────────────────────
notify = _NotificationService()
