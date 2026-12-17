# PoS/PoC-Ablage (360 Jet Fuel)

Holt Proofs of Sustainability (PoS) und Proofs of Compliance (PoC) automatisch aus dem SAF-Postfach, sichert die Originale unverändert und führt das Register nach ISCC EU (DOC-11).

Plan und Architektur: [PoS/PoC-Ablagetool ab 2027](https://claude.ai/artifact/ETYscfJdsJ7dGbDDhXBNKD). Compliance-Grundlage: „ISCC certification: key insights and plan to the audit“ v5 (13.11.2026).

## Stand: Phase 1 fertig, Phase 3 (Oberfläche) fertig, Phase 2 (PDF-Auslese) offen

| Baustein | Datei | Status |
| --- | --- | --- |
| Datenmodell (Register, Parteien, Lieferungen, Weitergaben, Prüfungen, Protokoll) | `app/models.py` | fertig |
| Write-once-Ablage der Originale mit SHA-256 | `app/storage.py` | fertig |
| Graph-Abholer mit Delta-Sync, Dublettenerkennung, SharePoint-Upload | `app/graph.py`, `app/fetcher.py`, `app/worker.py` | fertig, braucht App-Registrierung |
| Import des 2026-Excel-Registers | `app/import_2026.py` | fertig |
| Grobe Typerkennung (PoC/PoS/SDS) aus Dateiname und Betreff | `app/classify.py` | fertig |
| PDF-Auslese und die drei PoC-Prüfungen | | Phase 2 |
| Web-Oberfläche: Register, Prüfliste, Dokumentansicht, Download mit Protokoll | `app/web.py`, `app/templates/` | fertig |
| Login über Microsoft (nur eigener Tenant), Nutzer- und Rollenverwaltung in der Oberfläche | `app/auth.py`, `/nutzer` | fertig |

## ISCC-Grundsätze im Code

- Originale werden nur einmal geschrieben, danach schreibgeschützt; die Prüfsumme beweist, dass sie unverändert sind.
- Das Protokoll ist nur-anhängend: Postgres verweigert UPDATE und DELETE per Trigger. Dateien können nicht gelöscht werden.
- Im Postfach wird nichts verändert. Aus dem Postfach gelöschte Mails bleiben im Tool erhalten.
- Dubletten und Korrekturen werden markiert, nie gelöscht.

## Entwicklung

```bash
pip install -e '.[dev]'
pytest
```

Einrichtung auf dem Server: [docs/SETUP.md](docs/SETUP.md).
