import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

import pytest

from storage import LocalObjectStorage, SupabaseObjectStorage, get_storage


def test_local_round_trip(tmp_path: Path):
    store = LocalObjectStorage(tmp_path)
    store.put("user-1/clip.webm", b"bark-bytes", "audio/webm")
    data, content_type = store.open("user-1/clip.webm")
    assert data == b"bark-bytes"
    assert content_type == "audio/webm"
    store.delete("user-1/clip.webm")
    with pytest.raises(FileNotFoundError):
        store.open("user-1/clip.webm")


def test_rejects_path_escape(tmp_path: Path):
    store = LocalObjectStorage(tmp_path)
    with pytest.raises(ValueError):
        store.put("../escape.webm", b"x", "audio/webm")
    with pytest.raises(ValueError):
        store.put("/abs.webm", b"x", "audio/webm")


def test_factory_default_is_local(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CLIP_STORAGE", "local")
    monkeypatch.setenv("CLIP_STORAGE_DIR", str(tmp_path))
    store = get_storage()
    store.put("a/b.webm", b"1", "audio/webm")
    assert (tmp_path / "a" / "b.webm").read_bytes() == b"1"


def test_supabase_factory(monkeypatch):
    monkeypatch.setenv("CLIP_STORAGE", "supabase")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    with pytest.raises(ValueError):
        get_storage()
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co/")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "secret")
    store = get_storage()
    assert isinstance(store, SupabaseObjectStorage)
    assert store.base == "https://proj.supabase.co/storage/v1/object/clips"


class _FakeBucket:
    """Stands in for urlopen: an in-memory bucket that answers like Supabase Storage."""

    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        key = req.full_url.split("/object/clips/", 1)[1]
        if req.get_method() == "POST":
            self.objects[key] = (req.data, req.get_header("Content-type"))
            body, headers = b"{}", {}
        elif key not in self.objects:
            raise urllib.error.HTTPError(req.full_url, 400, "not found", {}, BytesIO(b"{}"))
        elif req.get_method() == "GET":
            data, content_type = self.objects[key]
            body, headers = data, {"Content-Type": content_type}
        else:
            del self.objects[key]
            body, headers = b"[]", {}
        res = BytesIO(body)
        res.headers = headers
        return res


def test_supabase_round_trip(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(urllib.request, "urlopen", bucket)
    store = SupabaseObjectStorage("https://proj.supabase.co", "secret", "clips")
    store.put("user-1/clip 1.webm", b"bark-bytes", "audio/webm")
    first = bucket.requests[0]
    assert first.full_url == "https://proj.supabase.co/storage/v1/object/clips/user-1/clip%201.webm"
    assert first.get_header("Authorization") == "Bearer secret"
    assert first.get_header("X-upsert") == "true"
    assert store.open("user-1/clip 1.webm") == (b"bark-bytes", "audio/webm")
    store.delete("user-1/clip 1.webm")
    store.delete("user-1/clip 1.webm")  # already gone: no error, like the local store
    with pytest.raises(FileNotFoundError):
        store.open("user-1/clip 1.webm")
    with pytest.raises(ValueError):
        store.put("../escape.webm", b"x", "audio/webm")


def test_duel_take_wav():
    import io
    import wave

    import numpy as np

    import clips

    data = clips._wav(np.array([0.0, 0.5, -2.0], dtype="<f4"), 16000)
    w = wave.open(io.BytesIO(data))
    assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (16000, 1, 2, 3)
    assert np.frombuffer(w.readframes(3), "<i2").tolist() == [0, 16383, -32767]  # clipped to -1
