"""
Notification Service
====================
Sends alerts via email (Gmail SMTP) and logs to console.
All notification calls are fire-and-forget; failures never crash the pipeline.

MVC Role: Service layer.
"""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional
from loguru import logger

from config.settings import config


class NotificationService:

    def _send_email(self, subject: str, body: str) -> None:
        if not config.email.enabled:
            return
        try:
            msg = MIMEMultipart()
            msg["From"] = config.email.sender
            msg["To"] = config.email.recipient
            msg["Subject"] = subject
            msg.attach(MIMEText(body, "html"))
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as srv:
                srv.login(config.email.sender, config.email.password)
                srv.send_message(msg)
            logger.info(f"Email sent: {subject}")
        except Exception as exc:
            logger.warning(f"Email failed: {exc}")

    def trade_alert(self, signal: str, price: float, confidence: float, strategy: str = "") -> None:
        subject = f"Trade Alert: {signal} @ ₹{price:,.0f}"
        body = (
            f"<b>Signal:</b> {signal}<br>"
            f"<b>Price:</b> ₹{price:,.2f}<br>"
            f"<b>Confidence:</b> {confidence:.1f}%<br>"
            f"<b>Strategy:</b> {strategy}"
        )
        logger.info(f"TRADE ALERT | {signal} @ ₹{price:,.2f} | conf={confidence:.1f}%")
        self._send_email(subject, body)

    def system_alert(self, message: str, level: str = "INFO") -> None:
        logger.log(level, f"SYSTEM ALERT | {message}")
        self._send_email(f"[{level}] Trading System Alert", f"<pre>{message}</pre>")

    def daily_summary(self, pnl: float, trades: int, win_rate: float) -> None:
        subject = f"Daily Summary: PnL ₹{pnl:,.0f} | {trades} trades | {win_rate:.1f}% win"
        body = (
            f"<b>Net PnL:</b> ₹{pnl:,.2f}<br>"
            f"<b>Trades:</b> {trades}<br>"
            f"<b>Win Rate:</b> {win_rate:.1f}%"
        )
        logger.info(f"DAILY SUMMARY | pnl={pnl:.2f} trades={trades} win_rate={win_rate:.1f}%")
        self._send_email(subject, body)


# Convenience function so existing code can call `notify(...)` directly
_svc = NotificationService()


def notify(event: str, **kwargs) -> None:
    """Generic notification dispatcher."""
    if event == "trade_alert":
        _svc.trade_alert(**kwargs)
    elif event == "system_alert":
        _svc.system_alert(**kwargs)
    elif event == "daily_summary":
        _svc.daily_summary(**kwargs)
    else:
        logger.info(f"NOTIFY [{event}]: {kwargs}")


notification_service = _svc
