"""
Zerodha Integration Router
Handles credential management, authentication flow, account info, and notification settings.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional
import os
import re

from utils.zerodha_client import zerodha_client
from utils.notification_service import notify
from config.settings import config
from loguru import logger

router = APIRouter(prefix="/api/zerodha", tags=["zerodha"])


# ── Request / Response models ─────────────────────────────────────────────────

class CredentialsRequest(BaseModel):
    api_key: str
    api_secret: str
    user_id: str
    password: Optional[str] = None
    totp_secret: Optional[str] = None


class SessionRequest(BaseModel):
    request_token: str


class AccessTokenRequest(BaseModel):
    access_token: str


class NotificationSettingsRequest(BaseModel):
    enable_telegram: bool = False
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    enable_email: bool = False
    email_user: Optional[str] = None
    email_password: Optional[str] = None
    email_recipient: Optional[str] = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _write_env_key(key: str, value: str):
    """Update or append a key=value pair in .env without disturbing other lines."""
    env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    try:
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                content = f.read()
            pattern = rf"^{re.escape(key)}\s*=.*$"
            replacement = f"{key}={value}"
            new_content, n = re.subn(pattern, replacement, content, flags=re.MULTILINE)
            if n == 0:
                new_content = content.rstrip("\n") + f"\n{key}={value}\n"
        else:
            new_content = f"{key}={value}\n"
        with open(env_path, "w", encoding="utf-8") as f:
            f.write(new_content)
    except Exception as e:
        logger.error(f"_write_env_key({key}): {e}")


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/status")
def zerodha_status():
    """Return current Zerodha connection state."""
    profile = None
    user_name = None
    if zerodha_client.is_connected:
        try:
            profile = zerodha_client.get_profile()
            if profile:
                user_name = profile.get("user_name") or profile.get("user_id")
        except Exception:
            pass
    return {
        "is_configured": zerodha_client.is_configured,
        "is_connected": zerodha_client.is_connected,
        "user_id": config.zerodha.user_id,
        "user_name": user_name,
    }


@router.post("/credentials")
def save_credentials(body: CredentialsRequest):
    """Save Zerodha API credentials to .env and reload the client."""
    try:
        zerodha_client.save_credentials(
            api_key=body.api_key,
            api_secret=body.api_secret,
            user_id=body.user_id,
            password=body.password,
            totp_secret=body.totp_secret,
        )
        return {
            "success": True,
            "is_configured": zerodha_client.is_configured,
            "login_url": zerodha_client.login_url(),
        }
    except Exception as e:
        logger.error(f"save_credentials: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/login-url")
def get_login_url():
    """Return the KiteConnect login URL to redirect the user."""
    if not zerodha_client.is_configured:
        raise HTTPException(status_code=400, detail="Zerodha not configured. Save credentials first.")
    return {"login_url": zerodha_client.login_url()}


@router.get("/callback")
def zerodha_callback(request_token: str, action: Optional[str] = None, status: Optional[str] = None):
    """
    Zerodha redirects here after login with ?request_token=XXX&action=login&status=success.
    Auto-exchanges the request_token for an access token.
    """
    if status and status != "success":
        raise HTTPException(status_code=400, detail=f"Zerodha login failed: status={status}")
    if not request_token:
        raise HTTPException(status_code=400, detail="request_token missing from callback")
    try:
        access_token = zerodha_client.generate_session(request_token)
        if access_token:
            notify.zerodha_connected(config.zerodha.user_id or "unknown")
            return {"success": True, "message": "Zerodha connected successfully.", "access_token_set": True}
        raise HTTPException(status_code=500, detail="Failed to generate session.")
    except Exception as e:
        logger.error(f"zerodha_callback: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/generate-session")
def generate_session(body: SessionRequest):
    """Exchange a request_token for an access_token and persist it."""
    if not zerodha_client.is_configured:
        raise HTTPException(status_code=400, detail="Zerodha not configured.")
    try:
        access_token = zerodha_client.generate_session(body.request_token)
        if access_token:
            notify.zerodha_connected(config.zerodha.user_id or "unknown")
            return {"success": True, "is_connected": True}
        raise HTTPException(status_code=500, detail="Session generation returned empty token.")
    except Exception as e:
        logger.error(f"generate_session: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/set-access-token")
def set_access_token(body: AccessTokenRequest):
    """Manually set an access token (skip the login flow)."""
    if not zerodha_client.is_configured:
        raise HTTPException(status_code=400, detail="Zerodha not configured.")
    try:
        zerodha_client.set_access_token(body.access_token, persist=True)
        notify.zerodha_connected(config.zerodha.user_id or "unknown")
        return {"success": True, "is_connected": zerodha_client.is_connected}
    except Exception as e:
        logger.error(f"set_access_token: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/disconnect")
def disconnect():
    """Clear the stored access token to disconnect from Zerodha."""
    try:
        _write_env_key("ZERODHA_ACCESS_TOKEN", "")
        os.environ["ZERODHA_ACCESS_TOKEN"] = ""
        zerodha_client._reload_from_config()
        notify.zerodha_disconnected()
        return {"success": True, "is_connected": False}
    except Exception as e:
        logger.error(f"disconnect: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/profile")
def get_profile():
    """Return Zerodha user profile."""
    if not zerodha_client.is_connected:
        raise HTTPException(status_code=400, detail="Zerodha not connected.")
    try:
        profile = zerodha_client.get_profile()
        return profile or {}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/account")
def get_account():
    """Return margins and profile for the connected account."""
    if not zerodha_client.is_connected:
        raise HTTPException(status_code=400, detail="Zerodha not connected.")
    try:
        profile = zerodha_client.get_profile()
        margins = None
        try:
            margins = zerodha_client._kite.margins()
        except Exception:
            pass
        return {
            "profile": profile,
            "margins": margins,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/notification-status")
def notification_status():
    """Return current notification configuration state."""
    return notify.status()


@router.post("/notification-settings")
def save_notification_settings(body: NotificationSettingsRequest):
    """Persist notification settings to .env and reload."""
    try:
        _write_env_key("ENABLE_TELEGRAM_ALERTS", "true" if body.enable_telegram else "false")
        if body.telegram_bot_token:
            _write_env_key("TELEGRAM_BOT_TOKEN", body.telegram_bot_token)
            os.environ["TELEGRAM_BOT_TOKEN"] = body.telegram_bot_token
        if body.telegram_chat_id:
            _write_env_key("TELEGRAM_CHAT_ID", body.telegram_chat_id)
            os.environ["TELEGRAM_CHAT_ID"] = body.telegram_chat_id

        _write_env_key("ENABLE_EMAIL_ALERTS", "true" if body.enable_email else "false")
        if body.email_user:
            _write_env_key("EMAIL_USER", body.email_user)
            os.environ["EMAIL_USER"] = body.email_user
        if body.email_password:
            _write_env_key("EMAIL_PASSWORD", body.email_password)
            os.environ["EMAIL_PASSWORD"] = body.email_password
        if body.email_recipient:
            _write_env_key("EMAIL_RECIPIENT", body.email_recipient)
            os.environ["EMAIL_RECIPIENT"] = body.email_recipient

        os.environ["ENABLE_TELEGRAM_ALERTS"] = "true" if body.enable_telegram else "false"
        os.environ["ENABLE_EMAIL_ALERTS"] = "true" if body.enable_email else "false"

        return {"success": True, "notification_status": notify.status()}
    except Exception as e:
        logger.error(f"save_notification_settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))
