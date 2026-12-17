"""Datenmodell. Spalten folgen dem 2026-Register (Plan 'SAF-Nachweise: Ablagesystem PoS/PoC'),
damit die manuelle Ablage 2026 vollstaendig importiert werden kann."""
from datetime import date, datetime, timezone
from enum import StrEnum

from sqlalchemy import (JSON, Boolean, Date, DateTime, Enum, ForeignKey, Integer,
                        Numeric, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class DokTyp(StrEnum):
    POS = "PoS"
    POC = "PoC"
    SDS = "SDS"
    KORRESPONDENZ = "Korrespondenz"
    UNBEKANNT = "unbekannt"


class Bereich(StrEnum):
    """Drei Bereiche laut ISCC-Plan v5 (Federico, 13.11.2026)."""
    KUNDE = "Kundendokument"
    JF360_VOR_ZERTIFIKAT = "360JF vor Zertifikat - nicht weitergeben"
    ISCC_RECORD = "ISCC-Record ab Zertifikatsstart"
    OFFEN = "offen"


class Status(StrEnum):
    EINGANG = "Eingang"          # gesichert, noch nicht erkannt
    PRUEFLISTE = "Pruefliste"    # braucht einen Menschen
    ABGELEGT = "abgelegt"
    ERSETZT = "ersetzt"          # durch Korrektur/neue Version ersetzt
    DUBLETTE = "Dublette"


class Partei(Base):
    __tablename__ = "parteien"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)  # Rechtsperson, z.B. "Avcon Jet Malta Ltd"
    rolle: Mapped[str] = mapped_column(String(20))  # Lieferant | Kunde | eigen
    iscc_zertifikat: Mapped[str | None] = mapped_column(String(80))
    zertifikat_gueltig_bis: Mapped[date | None] = mapped_column(Date)
    absender_domains: Mapped[list | None] = mapped_column(JSON)


class Mail(Base):
    __tablename__ = "mails"
    id: Mapped[int] = mapped_column(primary_key=True)
    graph_id: Mapped[str | None] = mapped_column(String(300), unique=True)
    internet_message_id: Mapped[str | None] = mapped_column(String(500), index=True)
    absender: Mapped[str | None] = mapped_column(String(320))
    betreff: Mapped[str | None] = mapped_column(Text)
    eingang: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    eml_sha256: Mapped[str | None] = mapped_column(String(64))
    eml_pfad: Mapped[str | None] = mapped_column(Text)
    sharepoint_url: Mapped[str | None] = mapped_column(Text)
    quelle: Mapped[str] = mapped_column(String(30), default="graph")  # graph | import2026
    importiert_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    dateien: Mapped[list["Datei"]] = relationship(back_populates="mail")


class Datei(Base):
    """Ein Original, unveraendert gespeichert. Inhaltsadressiert ueber SHA-256."""
    __tablename__ = "dateien"
    __table_args__ = (UniqueConstraint("mail_id", "sha256", "originalname"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mail_id: Mapped[int | None] = mapped_column(ForeignKey("mails.id"))
    originalname: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str | None] = mapped_column(String(200))
    groesse: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    pfad: Mapped[str] = mapped_column(Text)
    sharepoint_url: Mapped[str | None] = mapped_column(Text)
    erste_datei_id: Mapped[int | None] = mapped_column(ForeignKey("dateien.id"))  # gesetzt = inhaltsgleiche Dublette
    mail: Mapped[Mail | None] = relationship(back_populates="dateien")


class Dokument(Base):
    """Eine Registerzeile (DOC-11)."""
    __tablename__ = "dokumente"
    id: Mapped[int] = mapped_column(primary_key=True)
    datei_id: Mapped[int | None] = mapped_column(ForeignKey("dateien.id"))
    typ: Mapped[DokTyp] = mapped_column(Enum(DokTyp, native_enum=False), default=DokTyp.UNBEKANNT)
    nummer: Mapped[str | None] = mapped_column(String(120), index=True)          # PoC-/PoS-Nummer
    pos_nummer_zugrunde: Mapped[str | None] = mapped_column(String(120))         # PoC: zugrunde liegende PoS
    schema_abgabe: Mapped[str | None] = mapped_column(String(120))               # PoC: Schema der Abgabe (z.B. ReFuelEU)
    abgabedatum: Mapped[date | None] = mapped_column(Date)
    ausstellungsdatum: Mapped[date | None] = mapped_column(Date)
    lieferant_id: Mapped[int | None] = mapped_column(ForeignKey("parteien.id"))
    empfaenger_name: Mapped[str | None] = mapped_column(String(300))             # wie auf dem Dokument
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("parteien.id"))
    flughafen_land: Mapped[str | None] = mapped_column(String(80))
    periode_label: Mapped[str | None] = mapped_column(String(20))                # 2026-03 | 2026-Q1 | 2026
    periode_von: Mapped[date | None] = mapped_column(Date)
    periode_bis: Mapped[date | None] = mapped_column(Date)
    menge: Mapped[float | None] = mapped_column(Numeric(18, 3))
    einheit: Mapped[str | None] = mapped_column(String(10))
    thg_werte: Mapped[dict | None] = mapped_column(JSON)                          # nur aus dem Lieferantendokument
    bereich: Mapped[Bereich] = mapped_column(Enum(Bereich, native_enum=False), default=Bereich.OFFEN)
    weitergebbar: Mapped[bool | None] = mapped_column(Boolean)
    version: Mapped[int] = mapped_column(Integer, default=1)
    ersetzt_durch_id: Mapped[int | None] = mapped_column(ForeignKey("dokumente.id"))
    status: Mapped[Status] = mapped_column(Enum(Status, native_enum=False), default=Status.EINGANG)
    ablage_pfad: Mapped[str | None] = mapped_column(Text)
    bemerkung: Mapped[str | None] = mapped_column(Text)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Lieferung(Base):
    __tablename__ = "lieferungen"
    id: Mapped[int] = mapped_column(primary_key=True)
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("parteien.id"))
    flughafen: Mapped[str | None] = mapped_column(String(10))
    datum: Mapped[date | None] = mapped_column(Date)
    menge: Mapped[float | None] = mapped_column(Numeric(18, 3))
    einheit: Mapped[str | None] = mapped_column(String(10))
    rechnungsnummer: Mapped[str | None] = mapped_column(String(80))
    udb_referenz: Mapped[str | None] = mapped_column(String(120))


class Weitergabe(Base):
    __tablename__ = "weitergaben"
    id: Mapped[int] = mapped_column(primary_key=True)
    dokument_id: Mapped[int] = mapped_column(ForeignKey("dokumente.id"))
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("parteien.id"))
    lieferung_id: Mapped[int | None] = mapped_column(ForeignKey("lieferungen.id"))
    menge: Mapped[float | None] = mapped_column(Numeric(18, 3))
    datum: Mapped[date] = mapped_column(Date)
    kanal: Mapped[str | None] = mapped_column(String(40))
    nutzer: Mapped[str] = mapped_column(String(320))
    split_dokument_id: Mapped[int | None] = mapped_column(ForeignKey("dokumente.id"))


class Pruefung(Base):
    __tablename__ = "pruefungen"
    id: Mapped[int] = mapped_column(primary_key=True)
    dokument_id: Mapped[int] = mapped_column(ForeignKey("dokumente.id"))
    art: Mapped[str] = mapped_column(String(60))
    ergebnis: Mapped[str] = mapped_column(String(20))  # ok | fehlt | fehler
    detail: Mapped[str | None] = mapped_column(Text)
    durch: Mapped[str] = mapped_column(String(320), default="system")
    zeitpunkt: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Protokoll(Base):
    """Pruefpfad: jede Aenderung. Nur anhaengen (Postgres-Trigger verweigert UPDATE/DELETE)."""
    __tablename__ = "protokoll"
    id: Mapped[int] = mapped_column(primary_key=True)
    zeitpunkt: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    nutzer: Mapped[str] = mapped_column(String(320))
    aktion: Mapped[str] = mapped_column(String(60))
    tabelle: Mapped[str] = mapped_column(String(40))
    datensatz_id: Mapped[int | None] = mapped_column(Integer)
    alt: Mapped[dict | None] = mapped_column(JSON)
    neu: Mapped[dict | None] = mapped_column(JSON)


class Rolle(StrEnum):
    ADMIN = "Admin"            # Nutzer und Rollen verwalten, alles sehen
    COMPLIANCE = "Compliance"  # pruefen, freigeben, weitergeben
    LESEN = "Lesen"            # Register und Dokumente ansehen, exportieren
    AUDITOR = "Auditor"        # befristet lesen, inkl. Protokoll


class Nutzer(Base):
    """Jeder Mitarbeiter mit Konto im Tenant kann sich anmelden; ohne Rolle sieht er nichts."""
    __tablename__ = "nutzer"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    entra_oid: Mapped[str | None] = mapped_column(String(64))
    rolle: Mapped[Rolle | None] = mapped_column(Enum(Rolle, native_enum=False))
    gueltig_bis: Mapped[date | None] = mapped_column(Date)  # z.B. fuer Auditoren
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    letzter_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def darf(self, *rollen: "Rolle", heute: date | None = None) -> bool:
        if not self.aktiv or self.rolle is None:
            return False
        if self.gueltig_bis and (heute or date.today()) > self.gueltig_bis:
            return False
        return self.rolle in rollen


class SyncStand(Base):
    """Delta-Link je Postfachordner, damit nur Neues abgeholt wird."""
    __tablename__ = "sync_stand"
    id: Mapped[int] = mapped_column(primary_key=True)
    mailbox: Mapped[str] = mapped_column(String(320))
    ordner: Mapped[str] = mapped_column(String(100))
    delta_link: Mapped[str | None] = mapped_column(Text)
    letzter_lauf: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("mailbox", "ordner"),)


def protokolliere(session, nutzer: str, aktion: str, obj, alt: dict | None = None, neu: dict | None = None):
    session.add(Protokoll(nutzer=nutzer, aktion=aktion, tabelle=obj.__tablename__,
                          datensatz_id=getattr(obj, "id", None), alt=alt, neu=neu))
