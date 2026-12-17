"""Web-App: Oberflaeche mit Microsoft-Login und Rollen, plus Gesundheitscheck."""
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from .config import get_settings
from .db import init_db, make_engine, make_session_factory
from .web import NoRole, NotLoggedIn, render, router


def create_app(session_factory=None) -> FastAPI:
    cfg = get_settings()
    app = FastAPI(title="PoS/PoC-Ablage 360 Jet Fuel", version="0.2.0", docs_url=None, redoc_url=None)
    if session_factory is None:
        engine = make_engine(cfg.database_url)
        init_db(engine)
        session_factory = make_session_factory(engine)
    app.state.session_factory = session_factory
    app.add_middleware(SessionMiddleware, secret_key=cfg.session_secret or secrets.token_urlsafe(32),
                       session_cookie="posoc_session", max_age=8 * 3600, same_site="lax",
                       https_only=cfg.public_url.startswith("https://"))
    app.include_router(router)

    @app.exception_handler(NotLoggedIn)
    def _login(request: Request, exc):
        return RedirectResponse("/login", status_code=302)

    @app.exception_handler(NoRole)
    def _norole(request: Request, exc):
        resp = render(request, "kein_zugriff.html", None)
        resp.status_code = 403
        return resp

    @app.get("/health")
    def health():
        with app.state.session_factory() as s:
            s.execute(text("select 1"))
        return {"ok": True}

    return app


