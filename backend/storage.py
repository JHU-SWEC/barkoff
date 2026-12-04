"""Object storage for bark clips.

Local disk is the default. CLIP_STORAGE=supabase keeps them in a private
Supabase Storage bucket instead (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY,
CLIP_BUCKET=clips). Callers always talk in storage keys, never paths or URLs.
"""

from __future__ import annotations

import os
import urllib.error
import urllib.request
from pathlib import PurePosixPath, Path
from typing import Protocol
from urllib.parse import quote


class ObjectStorage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def open(self, key: str) -> tuple[bytes, str]:
        """Return (bytes, content_type). Raises FileNotFoundError if missing."""
        ...

    def delete(self, key: str) -> None: ...


class LocalObjectStorage:
    """Files under a root directory. Key `a/b.webm` → `{root}/a/b.webm`."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._types = self.root / ".content-types"
        self._types.mkdir(exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"Invalid storage key: {key!r}")
        return path

    def _type_path(self, key: str) -> Path:
        # Parallel sidecar so content-type survives without guessing from extension.
        safe = key.replace("/", "__")
        return self._types / f"{safe}.type"

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self._type_path(key).write_text(content_type, encoding="utf-8")

    def open(self, key: str) -> tuple[bytes, str]:
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        content_type = "application/octet-stream"
        type_path = self._type_path(key)
        if type_path.is_file():
            content_type = type_path.read_text(encoding="utf-8").strip() or content_type
        return path.read_bytes(), content_type

    def delete(self, key: str) -> None:
        path = self._path(key)
        path.unlink(missing_ok=True)
        self._type_path(key).unlink(missing_ok=True)


def check_key(key: str) -> str:
    """Reject absolute keys and `..` so a bad key can't leave the root or the bucket."""
    parts = PurePosixPath(key).parts
    if not parts or key.startswith("/") or ".." in parts:
        raise ValueError(f"Invalid storage key: {key!r}")
    return key


class SupabaseObjectStorage:
    """A private Supabase Storage bucket over its REST API. The service role key is server-only."""

    def __init__(self, url: str, service_key: str, bucket: str, timeout: float = 20) -> None:
        self.base = f"{url.rstrip('/')}/storage/v1/object/{quote(bucket, safe='')}"
        self.headers = {"Authorization": f"Bearer {service_key}", "apikey": service_key}
        self.timeout = timeout

    def _request(self, method: str, key: str, data: bytes | None = None, headers: dict | None = None):
        url = f"{self.base}/{quote(check_key(key))}"
        req = urllib.request.Request(url, data=data, method=method, headers={**self.headers, **(headers or {})})
        return urllib.request.urlopen(req, timeout=self.timeout)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        with self._request("POST", key, data, {"Content-Type": content_type, "x-upsert": "true"}):
            pass

    def open(self, key: str) -> tuple[bytes, str]:
        try:
            with self._request("GET", key) as res:
                return res.read(), res.headers.get("Content-Type", "application/octet-stream")
        except urllib.error.HTTPError as err:
            # Storage answers a missing object with 400 or 404, depending on version.
            if err.code in (400, 404):
                raise FileNotFoundError(key) from err
            raise

    def delete(self, key: str) -> None:
        try:
            with self._request("DELETE", key):
                pass
        except urllib.error.HTTPError as err:
            if err.code not in (400, 404):
                raise


def default_local_root() -> Path:
    override = os.environ.get("CLIP_STORAGE_DIR", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / "data" / "clips"


def get_storage() -> ObjectStorage:
    """Factory. CLIP_STORAGE=local (default) or supabase."""
    kind = os.environ.get("CLIP_STORAGE", "local").strip().lower() or "local"
    if kind == "local":
        return LocalObjectStorage(default_local_root())
    if kind == "supabase":
        url = os.environ.get("SUPABASE_URL", "").strip()
        key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        if not url or not key:
            raise ValueError("CLIP_STORAGE=supabase needs SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
        return SupabaseObjectStorage(url, key, os.environ.get("CLIP_BUCKET", "clips").strip() or "clips")
    raise ValueError(f"Unknown CLIP_STORAGE={kind!r}; use local or supabase.")
