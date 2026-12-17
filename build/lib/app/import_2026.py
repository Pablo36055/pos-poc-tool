"""Import des manuellen 2026-Registers (SAF_Nachweisregister.xlsx) in die Datenbank.
Spaltennamen werden tolerant zugeordnet; unbekannte Spalten landen in 'bemerkung'.
Aufruf: python -m app.import_2026 <pfad.xlsx> [--blatt NAME]"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime

from openpyxl import load_workbook
from sqlalchemy import select

from .config import get_settings
from .db import init_db, make_engine, make_session_factory
from .models import Bereich, Dokument, DokTyp, Partei, Status, protokolliere

NUTZER = "system:import2026"

ALIASES = {
    "typ": ["typ", "type", "dokumenttyp"],
    "lieferant": ["lieferant", "supplier", "aussteller"],
    "flughafen_land": ["land/flughafen", "flughafen/land", "flughafen", "land", "airport"],
    "empfaenger": ["empfänger", "empfaenger", "empfänger auf dokument", "recipient"],
    "kunde": ["kunde", "customer"],
    "periode_von": ["periode von", "von", "period from"],
    "periode_bis": ["periode bis", "bis", "period to"],
    "periode": ["periode", "period"],
    "eingang": ["eingangsdatum", "eingang", "received"],
    "version": ["version"],
    "weitergebbar": ["weitergebbar", "weitergebbar (ja/nein)", "passable"],
    "weitergegeben_am": ["weitergegeben am", "forwarded"],
    "link_datei": ["link zur datei", "datei", "link datei", "file"],
    "link_mail": ["link zur mail", "mail", "link mail"],
    "bemerkung": ["bemerkung", "notes", "kommentar"],
    "menge": ["menge", "quantity", "menge (t)", "menge (m³)", "menge (m3)"],
    "einheit": ["einheit", "unit"],
    "nummer": ["nummer", "pos-/poc-nummer", "poc-nummer", "pos-nummer", "number"],
}


def _norm(h) -> str:
    return re.sub(r"\s+", " ", str(h or "")).strip().lower()


def map_headers(headers: list) -> dict[str, int]:
    idx: dict[str, int] = {}
    normed = [_norm(h) for h in headers]
    for key, names in ALIASES.items():
        for i, h in enumerate(normed):
            if h in names and i not in idx.values():
                idx[key] = i
                break
    return idx


def _date(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            pass
    return None


def _bool(v) -> bool | None:
    s = _norm(v)
    if s in ("ja", "yes", "y", "true", "1", "x"):
        return True
    if s in ("nein", "no", "n", "false", "0"):
        return False
    return None


def periode_label(von: date | None, bis: date | None, roh: str | None) -> str | None:
    if roh:
        return str(roh).strip()
    if not von:
        return None
    if not bis or (von.year, von.month) == (bis.year, bis.month):
        return f"{von:%Y-%m}"
    if von.month in (1, 4, 7, 10) and (bis.month - von.month) == 2 and von.year == bis.year:
        return f"{von.year}-Q{(von.month - 1) // 3 + 1}"
    if (von.month, bis.month) == (1, 12) and von.year == bis.year:
        return f"{von.year}"
    return f"{von:%Y-%m}_{bis:%Y-%m}"


def _partei(s, name: str | None, rolle: str) -> Partei | None:
    if not name:
        return None
    name = str(name).strip()
    p = s.scalar(select(Partei).where(Partei.name == name))
    if not p:
        p = Partei(name=name, rolle=rolle)
        s.add(p)
        s.flush()
    return p


def import_rows(s, headers: list, rows) -> int:
    m = map_headers(headers)
    if "typ" not in m and "nummer" not in m:
        raise ValueError(f"Keine Register-Spalten erkannt in: {headers}")
    unmapped = [i for i in range(len(headers)) if i not in m.values() and headers[i]]
    n = 0
    for row in rows:
        if not any(c not in (None, "") for c in row):
            continue
        g = lambda k: row[m[k]] if k in m and m[k] < len(row) else None  # noqa: E731
        typ_raw = _norm(g("typ"))
        typ = DokTyp.POC if "poc" in typ_raw else DokTyp.POS if "pos" in typ_raw else DokTyp.UNBEKANNT
        weitergebbar = _bool(g("weitergebbar"))
        kunde = _partei(s, g("kunde"), "Kunde")
        lief = _partei(s, g("lieferant"), "Lieferant")
        empf = (str(g("empfaenger")).strip() if g("empfaenger") else None)
        if weitergebbar is False or (empf and "360 jet fuel" in empf.lower()):
            bereich = Bereich.JF360_VOR_ZERTIFIKAT
            weitergebbar = False
        else:
            bereich = Bereich.KUNDE
        von, bis = _date(g("periode_von")), _date(g("periode_bis"))
        extra = "; ".join(f"{headers[i]}: {row[i]}" for i in unmapped if i < len(row) and row[i] not in (None, ""))
        bem = "; ".join(x for x in [str(g("bemerkung") or "").strip(), extra,
                                     f"Link Mail: {g('link_mail')}" if g("link_mail") else ""] if x)
        try:
            version = int(str(g("version") or "1").lower().lstrip("v"))
        except ValueError:
            version = 1
        dok = Dokument(
            typ=typ, nummer=(str(g("nummer")).strip() if g("nummer") else None),
            lieferant_id=lief.id if lief else None,
            empfaenger_name=empf, kunde_id=kunde.id if kunde else None,
            flughafen_land=(str(g("flughafen_land")).strip() if g("flughafen_land") else None),
            periode_von=von, periode_bis=bis,
            periode_label=periode_label(von, bis, g("periode")),
            menge=g("menge") if isinstance(g("menge"), (int, float)) else None,
            einheit=g("einheit"), bereich=bereich, weitergebbar=weitergebbar, version=version,
            status=Status.ABGELEGT, ablage_pfad=g("link_datei"), bemerkung=bem or None,
        )
        s.add(dok)
        s.flush()
        protokolliere(s, NUTZER, "import_2026", dok, neu={"zeile": [str(c) if c is not None else None for c in row]})
        n += 1
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--blatt")
    a = ap.parse_args(argv)
    wb = load_workbook(a.xlsx, data_only=True, read_only=True)
    ws = wb[a.blatt] if a.blatt else wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    headers = list(next(it))
    engine = make_engine(get_settings().database_url)
    init_db(engine)
    with make_session_factory(engine).begin() as s:
        n = import_rows(s, headers, it)
    print(f"{n} Zeilen importiert")
    return 0


if __name__ == "__main__":
    sys.exit(main())
