"""Anmeldung ueber Microsoft Entra ID (OpenID Connect, Authorization Code Flow).
Jeder Nutzer des eigenen Tenants kann sich anmelden; Rechte kommen ausschliesslich aus der Rolle
in der Tabelle 'nutzer', die ein Admin in der Oberflaeche vergibt."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

import msal
from fastapi import HTTPException, Request
from sqlalchemy import func, select

from .config import Settings
from .models import Nutzer, Rolle, protokolliere


class LoginRequired(Exception):
    pass


def _msal_app(cfg: Settings) -> msal.ConfidentialClientApplication:
    with open(cfg.client_cert_path, encoding="utf-8") as fh:
        key = fh.read()
    return msal.ConfidentialClientApplication(
        cfg.client_id, authority=f"https://login.microsoftonline.com/{cfg.tenant_id}",
        client_credential={"private_key": key, "thumbprint": cfg.client_cert_thumbprint})


def redirect_uri(cfg: Settings) -> str:
    return cfg.public_url.rstrip("/") + "/auth/callback"


def start_login(request: Request, cfg: Settings) -> str:
    flow = _msal_app(cfg).initiate_auth_code_flow(scopes=[], redirect_uri=redirect_uri(cfg),
                                                  prompt="select_account")
    request.session["auth_flow"] = flow
    return flow["auth_uri"]


def admin_emails(cfg: Settings) -> set[str]:
    return {e.strip().lower() for e in cfg.admin_emails.split(",") if e.strip()}


def upsert_user(s, cfg: Settings, claims: dict) -> Nutzer:
    """Legt den Nutzer beim ersten Login an. Rolle Admin nur fuer ADMIN_EMAILS und nur,
    wenn er noch keine Rolle hat (eine spaeter entzogene Rolle kommt nicht von selbst zurueck,
    ausser es gibt ueberhaupt keinen aktiven Admin mehr)."""
    if claims.get("tid") != cfg.tenant_id:
        raise HTTPException(403, "Nur Konten des eigenen Microsoft-Tenants sind zugelassen.")
    email = (claims.get("preferred_username") or claims.get("email") or "").lower()
    if not email:
        raise HTTPException(403, "Konto ohne E-Mail-Adresse")
    u = s.scalar(select(Nutzer).where(Nutzer.email == email))
    neu = u is None
    if neu:
        u = Nutzer(email=email, name=claims.get("name"), entra_oid=claims.get("oid"))
        s.add(u)
        s.flush()
        protokolliere(s, email, "nutzer_angelegt", u, neu={"email": email})
    u.name = claims.get("name") or u.name
    u.entra_oid = claims.get("oid") or u.entra_oid
    u.letzter_login = datetime.now(timezone.utc)
    if email in admin_emails(cfg) and u.rolle is None:
        aktive_admins = s.scalar(select(func.count(Nutzer.id)).where(Nutzer.rolle == Rolle.ADMIN,
                                                                     Nutzer.aktiv.is_(True)))
        if neu or aktive_admins == 0:
            u.rolle, u.aktiv = Rolle.ADMIN, True
            protokolliere(s, "system:bootstrap", "rolle_gesetzt", u, alt={"rolle": None}, neu={"rolle": "Admin"})
    protokolliere(s, email, "login", u)
    return u


def finish_login(request: Request, cfg: Settings, s) -> Nutzer:
    flow = request.session.pop("auth_flow", None)
    if not flow:
        raise HTTPException(400, "Anmeldung abgelaufen, bitte erneut versuchen")
    result = _msal_app(cfg).acquire_token_by_auth_code_flow(flow, dict(request.query_params))
    if "id_token_claims" not in result:
        raise HTTPException(401, f"Anmeldung fehlgeschlagen: {result.get('error_description', result.get('error'))}")
    u = upsert_user(s, cfg, result["id_token_claims"])
    request.session.clear()
    request.session["uid"] = u.id
    request.session["csrf"] = secrets.token_urlsafe(24)
    return u
