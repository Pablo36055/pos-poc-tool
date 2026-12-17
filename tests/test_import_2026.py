from datetime import date

from sqlalchemy import select

from app.import_2026 import import_rows, periode_label
from app.models import Bereich, Dokument, DokTyp, Partei


HEAD = ["Typ", "Lieferant", "Land/Flughafen", "Empfänger", "Kunde", "Periode von", "Periode bis",
        "Eingangsdatum", "Version", "Weitergebbar", "Weitergegeben am", "Link zur Datei", "Link zur Mail",
        "Bemerkung", "Menge", "Nummer", "Extra-Spalte"]


def test_import_maps_columns_and_areas(sf):
    rows = [
        ["PoC", "OMV", "VIE", "Avcon Jet AG", "Avcon Jet AG", date(2026, 7, 1), date(2026, 9, 30),
         date(2026, 10, 5), 1, "Ja", None, "https://sp/x.pdf", "https://mail/1", "", 12.5, "OMV-123", "foo"],
        ["PoC", "OMV Petrom", "RO", "360 Jet Fuel Limited", None, date(2026, 10, 1), date(2026, 10, 31),
         date(2026, 11, 3), "v2", "Nein", None, "https://sp/y.pdf", None, "UPDATE", None, "P-9", None],
        [None] * len(HEAD),
    ]
    with sf.begin() as s:
        assert import_rows(s, HEAD, rows) == 2
    with sf() as s:
        a, b = s.scalars(select(Dokument).order_by(Dokument.id)).all()
        assert a.typ == DokTyp.POC and a.periode_label == "2026-Q3" and a.bereich == Bereich.KUNDE
        assert a.weitergebbar is True and float(a.menge) == 12.5 and "Extra-Spalte: foo" in a.bemerkung
        assert b.bereich == Bereich.JF360_VOR_ZERTIFIKAT and b.weitergebbar is False and b.version == 2
        assert b.periode_label == "2026-10"
        assert {p.name for p in s.scalars(select(Partei))} == {"OMV", "OMV Petrom", "Avcon Jet AG"}


def test_periode_label():
    assert periode_label(date(2026, 1, 1), date(2026, 12, 31), None) == "2026"
    assert periode_label(date(2026, 4, 1), date(2026, 6, 30), None) == "2026-Q2"
