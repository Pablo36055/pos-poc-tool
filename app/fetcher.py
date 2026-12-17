"""Holt neue Mails aus SAFDocs, sichert .eml und Anhaenge unveraendert und legt Registerzeilen an.
Im Postfach wird nichts veraendert (nur lesen)."""
from __future__ import annotations

import email
import email.policy
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from sqlalchemy import select

from .classify import guess_type
from .graph import MailSource, MessageMeta
from .models import Datei, Dokument, DokTyp, Mail, Status, SyncStand, protokolliere
from .storage import OriginalStore

log = logging.getLogger(__name__)
SYSTEM = "system:abholer"
DOC_EXT = (".pdf", ".xlsx", ".xls", ".docx", ".doc", ".zip", ".msg", ".eml", ".jpg", ".png")


class Uploader:
    """Optionaler Upload in SharePoint. None = nur lokale Ablage."""
    def __init__(self, client, site_id: str, root: str):
        self.client, self.site_id, self.root = client, site_id, root.strip("/")

    def put(self, rel: str, data: bytes) -> str:
        return self.client.upload(self.site_id, f"{self.root}/{rel}", data)


def _parse_dt(meta: MessageMeta, msg) -> datetime | None:
    if meta.received:
        return datetime.fromisoformat(meta.received.replace("Z", "+00:00"))
    if msg["Date"]:
        try:
            return parsedate_to_datetime(msg["Date"])
        except (TypeError, ValueError):
            return None
    return None


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in " ._-()" else "_" for c in name).strip()[:150] or "datei"


def attachments(msg):
    for part in msg.walk():
        if part.is_multipart():
            continue
        fn = part.get_filename()
        if not fn:
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        yield fn, part.get_content_type(), payload


def ingest_message(session, store: OriginalStore, source: MailSource, meta: MessageMeta,
                   uploader: Uploader | None = None) -> Mail | None:
    if session.scalar(select(Mail).where(Mail.graph_id == meta.graph_id)):
        return None
    raw = source.mime(meta.graph_id)
    eml_digest, eml_path = store.put(raw, ".eml")
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    received = _parse_dt(meta, msg)

    mail = Mail(graph_id=meta.graph_id,
                internet_message_id=meta.internet_message_id or msg["Message-ID"],
                absender=meta.sender, betreff=meta.subject or msg["Subject"], eingang=received,
                eml_sha256=eml_digest, eml_pfad=str(eml_path))
    # Gleiche Mail (z.B. Repsol schickt doppelt) an der Message-ID erkennen
    twin = None
    if mail.internet_message_id:
        twin = session.scalar(select(Mail).where(Mail.internet_message_id == mail.internet_message_id))
    session.add(mail)
    session.flush()
    protokolliere(session, SYSTEM, "mail_gesichert", mail,
                  neu={"betreff": mail.betreff, "absender": mail.absender, "sha256": eml_digest,
                       "zwilling_von_mail": twin.id if twin else None})

    folder = f"00_Eingang_Original/{(received or datetime.now(timezone.utc)):%Y/%Y-%m-%d}_{mail.id:06d}"
    if uploader:
        mail.sharepoint_url = uploader.put(f"{folder}/mail.eml", raw)

    for fn, ctype, data in attachments(msg):
        digest, path = store.put(data)
        first = session.scalar(select(Datei).where(Datei.sha256 == digest).order_by(Datei.id))
        datei = Datei(mail_id=mail.id, originalname=fn, content_type=ctype, groesse=len(data),
                      sha256=digest, pfad=str(path), erste_datei_id=first.id if first else None)
        session.add(datei)
        session.flush()
        if uploader:
            datei.sharepoint_url = uploader.put(f"{folder}/{_safe(fn)}", data)
        protokolliere(session, SYSTEM, "anhang_gesichert", datei,
                      neu={"name": fn, "sha256": digest, "dublette_von": datei.erste_datei_id})

        if not fn.lower().endswith(DOC_EXT) or (ctype.startswith("image/") and len(data) < 20_000):
            continue  # Signatur-Logos u.ae. nicht ins Register
        typ = guess_type(fn, mail.betreff)
        dok = Dokument(datei_id=datei.id, typ=typ,
                       status=Status.DUBLETTE if first else
                       (Status.EINGANG if typ in (DokTyp.POC, DokTyp.POS) else Status.PRUEFLISTE),
                       bemerkung=f"inhaltsgleich mit Datei {first.id}" if first else None)
        session.add(dok)
        session.flush()
        protokolliere(session, SYSTEM, "registerzeile_angelegt", dok,
                      neu={"typ": str(typ), "status": str(dok.status)})
    return mail


def sync(session_factory, store: OriginalStore, source: MailSource, mailbox: str, folder: str,
         since, uploader: Uploader | None = None) -> int:
    """Ein Lauf: Delta seit letztem Stand abholen. Jede Mail in eigener Transaktion."""
    with session_factory() as s:
        stand = s.scalar(select(SyncStand).where(SyncStand.mailbox == mailbox, SyncStand.ordner == folder))
        delta_link = stand.delta_link if stand else None
    metas, new_link = source.delta(since, delta_link)
    n, fehler = 0, 0
    for meta in metas:
        if meta.removed:
            continue  # aus dem Postfach entfernt: Original bleibt bei uns erhalten
        try:
            with session_factory.begin() as s:
                if ingest_message(s, store, source, meta, uploader):
                    n += 1
        except Exception:
            fehler += 1
            log.exception("Mail %s fehlgeschlagen, wird im naechsten Lauf erneut versucht", meta.graph_id)
    if fehler:
        # Delta-Stand nicht weiterschieben, damit fehlgeschlagene Mails erneut kommen.
        log.warning("%d neue Mails gesichert, %d fehlgeschlagen", n, fehler)
        return n
    with session_factory.begin() as s:
        stand = s.scalar(select(SyncStand).where(SyncStand.mailbox == mailbox, SyncStand.ordner == folder))
        if not stand:
            stand = SyncStand(mailbox=mailbox, ordner=folder)
            s.add(stand)
        stand.delta_link = new_link
        stand.letzter_lauf = datetime.now(timezone.utc)
    log.info("%d neue Mails gesichert", n)
    return n
