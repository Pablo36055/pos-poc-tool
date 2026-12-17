"""Web-Oberflaeche: Register, Pruefliste, Dokumente, Nutzer- und Rollenverwaltung, Protokoll."""
from __future__ import annotations

import secrets
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select

from . import auth
from .config import get_settings
from .models import (Bereich, Datei, Dokument, DokTyp, Mail, Nutzer, Partei, Protokoll, Pruefung,
                     Rolle, Status, protokolliere)

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
router = APIRouter()
ALLE = (Rolle.ADMIN, Rolle.COMPLIANCE, Rolle.LESEN, Rolle.AUDITOR)


class NotLoggedIn(Exception):
    pass


class NoRole(Exception):
    pass


def get_db(request: Request):
    with request.app.state.session_factory.begin() as s:
        yield s


def current_user(request: Request, s=Depends(get_db)) -> Nutzer:
    uid = request.session.get("uid")
    u = s.get(Nutzer, uid) if uid else None
    if not u or not u.aktiv:
        raise NotLoggedIn()
    return u


def require(*rollen: Rolle):
    def dep(u: Nutzer = Depends(current_user)) -> Nutzer:
        if not u.darf(*rollen):
            raise NoRole()
        return u
    return dep


def check_csrf(request: Request, csrf: str = Form("")):
    if not csrf or not secrets.compare_digest(csrf, request.session.get("csrf", "")):
        raise HTTPException(403, "Sicherheitstoken ungueltig, bitte Seite neu laden")


def render(request: Request, name: str, user: Nutzer | None, **ctx):
    return templates.TemplateResponse(request, name, {"user": user, "csrf": request.session.get("csrf", ""),
                                                      "Rolle": Rolle, **ctx})


# --- Anmeldung -------------------------------------------------------------------------------
@router.get("/login")
def login(request: Request):
    return RedirectResponse(auth.start_login(request, get_settings()), status_code=302)


@router.get("/auth/callback")
def callback(request: Request, s=Depends(get_db)):
    auth.finish_login(request, get_settings(), s)
    return RedirectResponse("/", status_code=302)


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return render(request, "abgemeldet.html", None)


# --- Register --------------------------------------------------------------------------------
def _register_query(typ, status, bereich, q):
    stmt = select(Dokument).order_by(Dokument.id.desc())
    if typ:
        stmt = stmt.where(Dokument.typ == DokTyp(typ))
    if status:
        stmt = stmt.where(Dokument.status == Status(status))
    if bereich:
        stmt = stmt.where(Dokument.bereich == Bereich(bereich))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Dokument.nummer.ilike(like), Dokument.empfaenger_name.ilike(like),
                              Dokument.flughafen_land.ilike(like), Dokument.periode_label.ilike(like),
                              Dokument.bemerkung.ilike(like)))
    return stmt


@router.get("/", response_class=HTMLResponse)
def register(request: Request, typ: str = "", status: str = "", bereich: str = "", q: str = "",
             user=Depends(require(*ALLE)), s=Depends(get_db)):
    docs = s.scalars(_register_query(typ, status, bereich, q).limit(500)).all()
    parteien = {p.id: p.name for p in s.scalars(select(Partei))}
    offen = s.scalar(select(func.count(Dokument.id)).where(Dokument.status == Status.PRUEFLISTE))
    return render(request, "register.html", user, docs=docs, parteien=parteien, offen=offen,
                  f={"typ": typ, "status": status, "bereich": bereich, "q": q},
                  DokTyp=DokTyp, Status=Status, Bereich=Bereich)


@router.get("/pruefliste", response_class=HTMLResponse)
def pruefliste(request: Request, user=Depends(require(*ALLE)), s=Depends(get_db)):
    return register(request, status=Status.PRUEFLISTE.value, user=user, s=s)


@router.get("/dokument/{doc_id}", response_class=HTMLResponse)
def dokument(doc_id: int, request: Request, user=Depends(require(*ALLE)), s=Depends(get_db)):
    d = s.get(Dokument, doc_id) or _404()
    datei = s.get(Datei, d.datei_id) if d.datei_id else None
    mail = s.get(Mail, datei.mail_id) if datei and datei.mail_id else None
    checks = s.scalars(select(Pruefung).where(Pruefung.dokument_id == d.id).order_by(Pruefung.id)).all()
    verlauf = s.scalars(select(Protokoll).where(Protokoll.tabelle == "dokumente", Protokoll.datensatz_id == d.id)
                        .order_by(Protokoll.id)).all()
    parteien = {p.id: p.name for p in s.scalars(select(Partei))}
    return render(request, "dokument.html", user, d=d, datei=datei, mail=mail, checks=checks,
                  verlauf=verlauf, parteien=parteien)


@router.get("/datei/{datei_id}")
def datei(datei_id: int, user=Depends(require(*ALLE)), s=Depends(get_db)):
    f = s.get(Datei, datei_id) or _404()
    protokolliere(s, user.email, "datei_abgerufen", f)
    return FileResponse(f.pfad, filename=f.originalname, media_type=f.content_type or "application/octet-stream")


# --- Nutzer und Rollen -----------------------------------------------------------------------
@router.get("/nutzer", response_class=HTMLResponse)
def nutzer(request: Request, user=Depends(require(Rolle.ADMIN)), s=Depends(get_db)):
    alle = s.scalars(select(Nutzer).order_by(Nutzer.aktiv.desc(), Nutzer.email)).all()
    return render(request, "nutzer.html", user, alle=alle, fehler=request.query_params.get("fehler"))


def _aktive_admins(s) -> int:
    return s.scalar(select(func.count(Nutzer.id)).where(Nutzer.rolle == Rolle.ADMIN, Nutzer.aktiv.is_(True)))


def _set_role(s, actor: Nutzer, ziel: Nutzer, rolle: str, gueltig_bis: str, aktiv: bool):
    neu_rolle = Rolle(rolle) if rolle else None
    bis = date.fromisoformat(gueltig_bis) if gueltig_bis else None
    war_admin = ziel.rolle == Rolle.ADMIN and ziel.aktiv
    wird_admin = neu_rolle == Rolle.ADMIN and aktiv
    if war_admin and not wird_admin and _aktive_admins(s) <= 1:
        return "Der letzte Admin kann nicht entfernt werden. Erst einen weiteren Admin benennen."
    alt = {"rolle": ziel.rolle and ziel.rolle.value, "aktiv": ziel.aktiv,
           "gueltig_bis": ziel.gueltig_bis and ziel.gueltig_bis.isoformat()}
    ziel.rolle, ziel.gueltig_bis, ziel.aktiv = neu_rolle, bis, aktiv
    protokolliere(s, actor.email, "rolle_geaendert", ziel, alt=alt,
                  neu={"rolle": rolle or None, "aktiv": aktiv, "gueltig_bis": gueltig_bis or None})
    return None


@router.post("/nutzer/{nid}")
def nutzer_aendern(nid: int, request: Request, rolle: str = Form(""), gueltig_bis: str = Form(""),
                   aktiv: str = Form(""), _=Depends(check_csrf),
                   user=Depends(require(Rolle.ADMIN)), s=Depends(get_db)):
    ziel = s.get(Nutzer, nid) or _404()
    fehler = _set_role(s, user, ziel, rolle, gueltig_bis, aktiv == "1")
    return RedirectResponse("/nutzer" + (f"?fehler={fehler}" if fehler else ""), status_code=303)


@router.post("/nutzer")
def nutzer_einladen(request: Request, email: str = Form(...), rolle: str = Form(...),
                    gueltig_bis: str = Form(""), _=Depends(check_csrf),
                    user=Depends(require(Rolle.ADMIN)), s=Depends(get_db)):
    """Rolle vorab vergeben: die Person bekommt sie beim ersten Login automatisch."""
    email = email.strip().lower()
    if "@" not in email:
        return RedirectResponse("/nutzer?fehler=Ungueltige E-Mail-Adresse", status_code=303)
    ziel = s.scalar(select(Nutzer).where(Nutzer.email == email))
    if not ziel:
        ziel = Nutzer(email=email)
        s.add(ziel)
        s.flush()
        protokolliere(s, user.email, "nutzer_vorab_angelegt", ziel, neu={"email": email})
    fehler = _set_role(s, user, ziel, rolle, gueltig_bis, True)
    return RedirectResponse("/nutzer" + (f"?fehler={fehler}" if fehler else ""), status_code=303)


@router.get("/protokoll", response_class=HTMLResponse)
def protokoll(request: Request, user=Depends(require(Rolle.ADMIN, Rolle.AUDITOR)), s=Depends(get_db)):
    eintraege = s.scalars(select(Protokoll).order_by(Protokoll.id.desc()).limit(500)).all()
    return render(request, "protokoll.html", user, eintraege=eintraege)


def _404():
    raise HTTPException(404, "Nicht gefunden")
