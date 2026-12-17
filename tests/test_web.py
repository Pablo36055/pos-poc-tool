from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, web
from app.config import Settings
from app.main import create_app
from app.models import Datei, Dokument, DokTyp, Nutzer, Protokoll, Rolle, Status

TENANT = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def mk(sf):
    def _mk(email, rolle=None, aktiv=True, bis=None):
        with sf.begin() as s:
            u = Nutzer(email=email, rolle=rolle, aktiv=aktiv, gueltig_bis=bis)
            s.add(u)
            s.flush()
            return u.id
    return _mk


@pytest.fixture
def client_as(sf):
    def _client(uid):
        app = create_app(sf)

        def cu():
            with sf() as s:
                u = s.get(Nutzer, uid)
                if not u or not u.aktiv:
                    raise web.NotLoggedIn()
                return u
        app.dependency_overrides[web.current_user] = cu
        app.dependency_overrides[web.check_csrf] = lambda: None
        return TestClient(app, follow_redirects=False)
    return _client


def test_not_logged_in_redirects_to_login(sf):
    c = TestClient(create_app(sf), follow_redirects=False)
    r = c.get("/")
    assert r.status_code == 302 and r.headers["location"] == "/login"
    assert c.get("/health").json() == {"ok": True}


def test_user_without_role_sees_no_data(sf, mk, client_as):
    r = client_as(mk("neu@firma.com")).get("/")
    assert r.status_code == 403 and "Noch kein Zugriff" in r.text


def test_expired_auditor_is_blocked(sf, mk, client_as):
    uid = mk("audit@cert.com", Rolle.AUDITOR, bis=date(2020, 1, 1))
    assert client_as(uid).get("/").status_code == 403


def test_register_lists_documents_and_flags_360(sf, mk, client_as):
    with sf.begin() as s:
        s.add(Dokument(typ=DokTyp.POC, nummer="OMV-1", status=Status.ABGELEGT, weitergebbar=False))
        s.add(Dokument(typ=DokTyp.POC, nummer="REP-2", status=Status.PRUEFLISTE))
    c = client_as(mk("leser@firma.com", Rolle.LESEN))
    r = c.get("/")
    assert r.status_code == 200 and "OMV-1" in r.text and "nicht weitergeben" in r.text
    assert "REP-2" in c.get("/pruefliste").text and "OMV-1" not in c.get("/pruefliste").text
    assert c.get("/nutzer").status_code == 403  # Lesen darf keine Nutzer verwalten


def test_download_is_logged(sf, mk, client_as, store):
    digest, path = store.put(b"%PDF poc")
    with sf.begin() as s:
        f = Datei(originalname="PoC.pdf", groesse=8, sha256=digest, pfad=str(path), content_type="application/pdf")
        s.add(f)
        s.flush()
        fid = f.id
    r = client_as(mk("leser@firma.com", Rolle.LESEN)).get(f"/datei/{fid}")
    assert r.status_code == 200 and r.content == b"%PDF poc"
    with sf() as s:
        assert s.scalar(select(Protokoll).where(Protokoll.aktion == "datei_abgerufen")).nutzer == "leser@firma.com"


def test_admin_grants_access_to_new_employee(sf, mk, client_as):
    c = client_as(mk("chef@firma.com", Rolle.ADMIN))
    r = c.post("/nutzer", data={"email": "Eva@Firma.com", "rolle": "Compliance", "gueltig_bis": ""})
    assert r.status_code == 303 and "fehler" not in r.headers["location"]
    with sf() as s:
        eva = s.scalar(select(Nutzer).where(Nutzer.email == "eva@firma.com"))
        assert eva.rolle == Rolle.COMPLIANCE
        assert s.scalar(select(Protokoll).where(Protokoll.aktion == "rolle_geaendert")).nutzer == "chef@firma.com"


def test_last_admin_cannot_be_removed(sf, mk, client_as):
    uid = mk("chef@firma.com", Rolle.ADMIN)
    c = client_as(uid)
    r = c.post(f"/nutzer/{uid}", data={"rolle": "Lesen", "gueltig_bis": "", "aktiv": "1"})
    assert "fehler" in r.headers["location"]
    with sf() as s:
        assert s.get(Nutzer, uid).rolle == Rolle.ADMIN


def test_admin_can_lock_former_employee(sf, mk, client_as):
    admin = mk("chef@firma.com", Rolle.ADMIN)
    ex = mk("ex@firma.com", Rolle.COMPLIANCE)
    client_as(admin).post(f"/nutzer/{ex}", data={"rolle": "Compliance", "gueltig_bis": "", "aktiv": ""})
    assert client_as(ex).get("/").status_code == 302  # gesperrt = wie abgemeldet


def test_csrf_required_without_override(sf, mk):
    app = create_app(sf)
    uid = mk("chef@firma.com", Rolle.ADMIN)
    with sf() as s:
        u = s.get(Nutzer, uid)
    app.dependency_overrides[web.current_user] = lambda: u
    r = TestClient(app, follow_redirects=False).post("/nutzer", data={"email": "x@firma.com", "rolle": "Lesen", "csrf": "falsch"})
    assert r.status_code == 403


def cfg(admins=""):
    return Settings(tenant_id=TENANT, admin_emails=admins)


def test_bootstrap_admin_only_for_listed_email_and_own_tenant(sf):
    with sf.begin() as s:
        u = auth.upsert_user(s, cfg("boss@firma.com"), {"tid": TENANT, "preferred_username": "Boss@Firma.com", "name": "Boss"})
        assert u.rolle == Rolle.ADMIN
        v = auth.upsert_user(s, cfg("boss@firma.com"), {"tid": TENANT, "preferred_username": "mitarbeiter@firma.com"})
        assert v.rolle is None
        with pytest.raises(HTTPException):
            auth.upsert_user(s, cfg(), {"tid": "fremder-tenant", "preferred_username": "x@y.com"})


def test_revoked_admin_does_not_regain_role_while_other_admin_exists(sf, mk):
    mk("zweiter@firma.com", Rolle.ADMIN)
    with sf.begin() as s:
        u = Nutzer(email="boss@firma.com", rolle=None)
        s.add(u)
    with sf.begin() as s:
        u = auth.upsert_user(s, cfg("boss@firma.com"), {"tid": TENANT, "preferred_username": "boss@firma.com"})
        assert u.rolle is None
