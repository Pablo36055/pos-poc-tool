import os
import stat

import pytest

from app.storage import OriginalStore


def test_write_once_read_only(store):
    d1, p1 = store.put(b"abc")
    d2, p2 = store.put(b"abc")
    assert d1 == d2 and p1 == p2
    assert not os.stat(p1).st_mode & stat.S_IWUSR


def test_tamper_detected(store):
    d, p = store.put(b"original")
    os.chmod(p, 0o644)
    p.write_bytes(b"manipuliert")
    assert not store.verify(d)
    with pytest.raises(RuntimeError):
        store.put(b"original")
