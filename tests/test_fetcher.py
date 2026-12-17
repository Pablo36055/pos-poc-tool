from datetime import date
from email.message import EmailMessage

from sqlalchemy import func, select

from app.fetcher import sync
from app.graph import MessageMeta
from app.models import Datei, Dokument, DokTyp, Mail, Protokoll, Status, SyncStand


def make_eml(subject, attachments, msgid):
    m = EmailMessage()
    m["From"] = "aviacion@repsol.com"
    m["To"] = "SAFDocs@360jetfuel.com"
    m["Subject"] = subject
    m["Message-ID"] = msgid
    m.set_content("Anbei der PoC.")
    for name, data in attachments:
        m.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return m.as_bytes()


class FakeSource:
    def __init__(self, mails):
        self.mails = mails  # graph_id -> (meta, raw)
        self.calls = []

    def delta(self, since, delta_link):
        self.calls.append(delta_link)
        if delta_link == "LINK1":
            return [], "LINK2"
        return [meta for meta, _ in self.mails.values()], "LINK1"

    def mime(self, gid):
        return self.mails[gid][1]


def meta(gid, subject, msgid):
    return MessageMeta(gid, msgid, subject, "aviacion@repsol.com", "2026-04-10T08:00:00Z")


def test_sync_secures_mail_and_attachments(sf, store):
    pdf = b"%PDF-1.4 poc april"
    src = FakeSource({
        "g1": (meta("g1", "PoC April 2026", "<a@repsol>"),
               make_eml("PoC April 2026", [("PoC_2026-04_ES.pdf", pdf)], "<a@repsol>")),
    })
    assert sync(sf, store, src, "SAFDocs@360jetfuel.com", "inbox", date(2025, 6, 1)) == 1
    with sf() as s:
        mail = s.scalar(select(Mail))
        datei = s.scalar(select(Datei))
        dok = s.scalar(select(Dokument))
        assert mail.eml_sha256 and store.verify(mail.eml_sha256, ".eml")
        assert datei.originalname == "PoC_2026-04_ES.pdf" and store.verify(datei.sha256)
        assert dok.typ == DokTyp.POC and dok.status == Status.EINGANG
        assert s.scalar(select(func.count(Protokoll.id))) == 3
        assert s.scalar(select(SyncStand)).delta_link == "LINK1"


def test_duplicate_attachment_is_flagged_not_lost(sf, store):
    pdf = b"%PDF-1.4 same content"
    src = FakeSource({
        "g1": (meta("g1", "PoC", "<a@r>"), make_eml("PoC", [("PoC.pdf", pdf)], "<a@r>")),
        "g2": (meta("g2", "PoC", "<b@r>"), make_eml("PoC", [("PoC.pdf", pdf)], "<b@r>")),
    })
    sync(sf, store, src, "mbx", "inbox", date(2025, 6, 1))
    with sf() as s:
        docs = s.scalars(select(Dokument).order_by(Dokument.id)).all()
        assert [d.status for d in docs] == [Status.EINGANG, Status.DUBLETTE]
        assert s.scalar(select(func.count(Datei.id))) == 2  # beide Originale bleiben nachweisbar


def test_rerun_is_idempotent_and_uses_delta(sf, store):
    src = FakeSource({"g1": (meta("g1", "PoC", "<a@r>"), make_eml("PoC", [("PoC.pdf", b"x")], "<a@r>"))})
    sync(sf, store, src, "mbx", "inbox", date(2025, 6, 1))
    assert sync(sf, store, src, "mbx", "inbox", date(2025, 6, 1)) == 0
    assert src.calls == [None, "LINK1"]


def test_failed_mail_does_not_advance_delta(sf, store):
    class Broken(FakeSource):
        def mime(self, gid):
            raise IOError("Graph down")
    src = Broken({"g1": (meta("g1", "PoC", "<a@r>"), b"")})
    sync(sf, store, src, "mbx", "inbox", date(2025, 6, 1))
    with sf() as s:
        assert s.scalar(select(SyncStand)) is None
        assert s.scalar(select(func.count(Mail.id))) == 0


def test_sds_goes_to_review(sf, store):
    src = FakeSource({"g1": (meta("g1", "Safety Data Sheet", "<a@r>"),
                             make_eml("Safety Data Sheet", [("SDS_JetA1.pdf", b"sds")], "<a@r>"))})
    sync(sf, store, src, "mbx", "inbox", date(2025, 6, 1))
    with sf() as s:
        d = s.scalar(select(Dokument))
        assert d.typ == DokTyp.SDS and d.status == Status.PRUEFLISTE
