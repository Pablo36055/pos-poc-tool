"""Dauerlauf: alle POLL_SECONDS neue Mails abholen."""
import logging
import time

from .config import get_settings
from .db import init_db, make_engine, make_session_factory
from .fetcher import Uploader, sync
from .graph import GraphClient
from .storage import OriginalStore


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = get_settings()
    engine = make_engine(cfg.database_url)
    init_db(engine)
    sf = make_session_factory(engine)
    store = OriginalStore(cfg.storage_dir)
    client = GraphClient(cfg.tenant_id, cfg.client_id, cfg.client_cert_path, cfg.client_cert_thumbprint,
                         cfg.mailbox, cfg.mail_folder)
    uploader = Uploader(client, cfg.sharepoint_site_id, cfg.sharepoint_root_folder) if cfg.sharepoint_site_id else None
    while True:
        try:
            sync(sf, store, client, cfg.mailbox, cfg.mail_folder, cfg.backfill_since, uploader)
        except Exception:
            logging.exception("Lauf fehlgeschlagen")
        time.sleep(cfg.poll_seconds)


if __name__ == "__main__":
    main()
