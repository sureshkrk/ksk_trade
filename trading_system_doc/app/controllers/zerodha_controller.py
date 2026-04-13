"""
Zerodha Controller
==================
Handles Zerodha credential management and session operations.

MVC Role: Controller.
"""

from typing import Dict, Any
from loguru import logger


class ZerodhaController:

    def get_status(self) -> Dict[str, Any]:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        if not zerodha_service.is_configured:
            return {"is_connected": False, "message": "Credentials not configured"}
        if not zerodha_service.is_connected:
            return {"is_connected": False, "message": "Access token missing or expired"}
        profile = zerodha_service.get_profile() or {}
        return {
            "is_connected": True,
            "user_id": profile.get("user_id"),
            "user_name": profile.get("user_name"),
        }

    def get_login_url(self) -> Dict[str, Any]:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        url = zerodha_service.login_url()
        return {"login_url": url} if url else {"error": "Could not generate login URL"}

    def activate_session(self, request_token: str) -> Dict[str, Any]:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        token = zerodha_service.generate_session(request_token)
        if token:
            return {"status": "success", "access_token": token[:8] + "..."}
        return {"status": "error", "message": "Session generation failed"}

    def set_token(self, access_token: str) -> Dict[str, Any]:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        try:
            zerodha_service.set_access_token(access_token)
            return {"status": "success"}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    def save_credentials(self, api_key: str, api_secret: str, user_id: str) -> Dict[str, Any]:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        try:
            zerodha_service.save_credentials(api_key, api_secret, user_id)
            return {"status": "success"}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}


zerodha_controller = ZerodhaController()
