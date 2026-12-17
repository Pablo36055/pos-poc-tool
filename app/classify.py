"""Erste, grobe Einordnung beim Eingang (Phase 1). Die eigentliche Auslese aus dem PDF
(Nummern, Perioden, Mengen, THG-Werte) folgt in Phase 2."""
import re

from .models import DokTyp

_POC = re.compile(r"\b(poc|proof[\s_-]*of[\s_-]*compliance)\b", re.I)
_POS = re.compile(r"\b(pos|proof[\s_-]*of[\s_-]*sustainability|nachhaltigkeitsnachweis)\b", re.I)
_SDS = re.compile(r"\b(sds|msds|safety[\s_-]*data[\s_-]*sheet|sicherheitsdatenblatt)\b", re.I)


def guess_type(filename: str, subject: str | None) -> DokTyp:
    name = re.sub(r"[_\-.]", " ", filename or "")
    for text in (name, subject or ""):
        if _SDS.search(text):
            return DokTyp.SDS
        if _POC.search(text):
            return DokTyp.POC
        if _POS.search(text):
            return DokTyp.POS
    return DokTyp.UNBEKANNT
