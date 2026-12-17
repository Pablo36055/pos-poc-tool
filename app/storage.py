"""Unveraenderliche Ablage der Originale (write-once, inhaltsadressiert)."""
import hashlib
import os
from pathlib import Path


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class OriginalStore:
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, digest: str, suffix: str = "") -> Path:
        return self.root / digest[:2] / digest[2:4] / f"{digest}{suffix}"

    def put(self, data: bytes, suffix: str = "") -> tuple[str, Path]:
        """Speichert data einmalig. Existiert die Datei schon, wird nichts ueberschrieben."""
        digest = sha256(data)
        path = self.path_for(digest, suffix)
        if path.exists():
            if sha256(path.read_bytes()) != digest:
                raise RuntimeError(f"Integritaetsfehler: {path} passt nicht zu seiner Pruefsumme")
            return digest, path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        os.chmod(path, 0o444)  # nur lesen
        return digest, path

    def verify(self, digest: str, suffix: str = "") -> bool:
        path = self.path_for(digest, suffix)
        return path.exists() and sha256(path.read_bytes()) == digest
