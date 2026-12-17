"""Web-API. Phase 1: Gesundheitscheck und Lesesicht. Login (Entra ID) und Oberflaeche folgen in Phase 3;
bis dahin ist die API nur intern (nicht oeffentlich) erreichbar, siehe deploy/docker-compose.yml."""
from fastapi import Depends, FastAPI
from sqlalchemy import func, select

from .config import get_settings
from .db import init_db, make_engine, make_session_factory
from .models import Dokument, Mail

app = FastAPI(title="PoS/PoC-Ablage 360 Jet Fuel", version="0.1.0")
_engine = make_engine(get_settings().database_url)
init_db(_engine)
_sf = make_session_factory(_engine)


def session():
    with _sf() as s:
        yield s


@app.get("/health")
def health(s=Depends(session)):
    return {"ok": True, "mails": s.scalar(select(func.count(Mail.id))),
            "dokumente": s.scalar(select(func.count(Dokument.id)))}


@app.get("/register")
def register(limit: int = 100, s=Depends(session)):
    rows = s.scalars(select(Dokument).order_by(Dokument.id.desc()).limit(min(limit, 1000))).all()
    return [{"id": d.id, "typ": d.typ, "status": d.status, "bereich": d.bereich, "nummer": d.nummer,
             "periode": d.periode_label, "flughafen_land": d.flughafen_land, "empfaenger": d.empfaenger_name}
            for d in rows]
