"""Microsoft-Graph-Zugriff. Rechte sind per Exchange 'RBAC for Applications' auf das
SAFDocs-Postfach und per Sites.Selected auf die ISCC-Site beschraenkt (docs/SETUP.md)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from typing import Iterator, Protocol
from urllib.parse import quote

import httpx
import msal

GRAPH = "https://graph.microsoft.com/v1.0"


@dataclass
class MessageMeta:
    graph_id: str
    internet_message_id: str | None
    subject: str | None
    sender: str | None
    received: str | None
    removed: bool = False


class MailSource(Protocol):
    def delta(self, since: date, delta_link: str | None) -> tuple[list[MessageMeta], str]: ...
    def mime(self, graph_id: str) -> bytes: ...


class GraphClient:
    def __init__(self, tenant_id: str, client_id: str, cert_path: str, thumbprint: str,
                 mailbox: str, folder: str = "inbox", http: httpx.Client | None = None):
        with open(cert_path, encoding="utf-8") as fh:
            key = fh.read()
        self._app = msal.ConfidentialClientApplication(
            client_id,
            authority=f"https://login.microsoftonline.com/{tenant_id}",
            client_credential={"private_key": key, "thumbprint": thumbprint},
        )
        self.mailbox = mailbox
        self.folder = folder
        self.http = http or httpx.Client(timeout=60)

    def _token(self) -> str:
        res = self._app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        if "access_token" not in res:
            raise RuntimeError(f"Token-Fehler: {res.get('error')}: {res.get('error_description')}")
        return res["access_token"]

    def _get(self, url: str, **kw) -> httpx.Response:
        for attempt in range(5):
            r = self.http.get(url, headers={"Authorization": f"Bearer {self._token()}",
                                            "Prefer": "odata.maxpagesize=50"}, **kw)
            if r.status_code in (429, 503, 504):
                time.sleep(int(r.headers.get("Retry-After", 2 ** attempt)))
                continue
            r.raise_for_status()
            return r
        r.raise_for_status()
        return r

    def delta(self, since: date, delta_link: str | None) -> tuple[list[MessageMeta], str]:
        mbx = quote(self.mailbox)
        url = delta_link or (
            f"{GRAPH}/users/{mbx}/mailFolders/{self.folder}/messages/delta"
            f"?$select=id,internetMessageId,subject,from,receivedDateTime"
            f"&$filter=receivedDateTime+ge+{since.isoformat()}T00:00:00Z"
        )
        out: list[MessageMeta] = []
        while True:
            data = self._get(url).json()
            for m in data.get("value", []):
                out.append(MessageMeta(
                    graph_id=m["id"],
                    internet_message_id=m.get("internetMessageId"),
                    subject=m.get("subject"),
                    sender=((m.get("from") or {}).get("emailAddress") or {}).get("address"),
                    received=m.get("receivedDateTime"),
                    removed="@removed" in m,
                ))
            if "@odata.nextLink" in data:
                url = data["@odata.nextLink"]
                continue
            return out, data["@odata.deltaLink"]

    def mime(self, graph_id: str) -> bytes:
        return self._get(f"{GRAPH}/users/{quote(self.mailbox)}/messages/{graph_id}/$value").content

    # --- SharePoint (Sites.Selected) ---
    def upload(self, site_id: str, path: str, data: bytes) -> str:
        """Laedt eine Datei hoch, ohne Bestehendes zu ueberschreiben. Gibt die webUrl zurueck."""
        enc = quote(path)
        headers = {"Authorization": f"Bearer {self._token()}"}
        if len(data) <= 4 * 1024 * 1024:
            r = self.http.put(f"{GRAPH}/sites/{site_id}/drive/root:/{enc}:/content"
                              "?@microsoft.graph.conflictBehavior=fail",
                              headers=headers, content=data)
            if r.status_code == 409:  # existiert schon: unveraendert lassen
                return self._get(f"{GRAPH}/sites/{site_id}/drive/root:/{enc}").json()["webUrl"]
            r.raise_for_status()
            return r.json()["webUrl"]
        sess = self.http.post(f"{GRAPH}/sites/{site_id}/drive/root:/{enc}:/createUploadSession",
                              headers=headers,
                              json={"item": {"@microsoft.graph.conflictBehavior": "fail"}})
        if sess.status_code == 409:
            return self._get(f"{GRAPH}/sites/{site_id}/drive/root:/{enc}").json()["webUrl"]
        sess.raise_for_status()
        up = sess.json()["uploadUrl"]
        chunk = 16 * 320 * 1024
        last = None
        for start in range(0, len(data), chunk):
            part = data[start:start + chunk]
            end = start + len(part) - 1
            last = self.http.put(up, content=part, headers={
                "Content-Range": f"bytes {start}-{end}/{len(data)}"})
            last.raise_for_status()
        return last.json()["webUrl"]


def iter_since(source: MailSource, since: date, delta_link: str | None) -> Iterator[MessageMeta]:
    msgs, _ = source.delta(since, delta_link)
    yield from msgs
