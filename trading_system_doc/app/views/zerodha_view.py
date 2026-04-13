"""
Zerodha View (Router)
=====================
MVC Role: View.
Prefix: /api/zerodha
"""

from fastapi import APIRouter
from pydantic import BaseModel
from app.controllers.zerodha_controller import zerodha_controller

router = APIRouter(prefix="/api/zerodha", tags=["zerodha"])


class CredentialsPayload(BaseModel):
    api_key: str
    api_secret: str
    user_id: str


class TokenPayload(BaseModel):
    access_token: str


class RequestTokenPayload(BaseModel):
    request_token: str


@router.get("/status")
def get_status():
    return zerodha_controller.get_status()


@router.get("/login-url")
def get_login_url():
    return zerodha_controller.get_login_url()


@router.post("/activate")
def activate(payload: RequestTokenPayload):
    return zerodha_controller.activate_session(payload.request_token)


@router.post("/set-token")
def set_token(payload: TokenPayload):
    return zerodha_controller.set_token(payload.access_token)


@router.post("/save-credentials")
def save_credentials(payload: CredentialsPayload):
    return zerodha_controller.save_credentials(
        payload.api_key, payload.api_secret, payload.user_id
    )
