"""Upload and replay bark clips.

Audio bytes go through storage.get_storage() (local files today). Postgres
holds metadata and the storage key. Sign-in is required so clips attach to
an account; guests keep scores in the browser only.
"""

from __future__ import annotations

import io
import json
import re
import sys
import threading
import uuid
import wave
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

import accounts
import leaderboard as lb
import numpy as np

from storage import get_storage

CLIP_DAYS = 30
MAX_AUDIO_BYTES = 12 * 1024 * 1024
MAX_META_BYTES = 16 * 1024
META_HEADER = "X-Barkoff-Meta"

ALLOWED_TYPES = {
    "audio/webm": "webm",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
}

_CLIP_COLUMNS = """
    id, user_id, kind, storage_key, content_type, byte_size, duration_s,
    score, loudness, likeness, loudness_lufs, over_speech_lu, calibrated,
    client_take_id, created_at, expires_at
"""


class ClipError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _clip_json(row: tuple) -> dict:
    (
        clip_id,
        user_id,
        kind,
        storage_key,
        content_type,
        byte_size,
        duration_s,
        score,
        loudness,
        likeness,
        loudness_lufs,
        over_speech_lu,
        calibrated,
        client_take_id,
        created_at,
        expires_at,
    ) = row
    return {
        "id": str(clip_id),
        "userId": str(user_id),
        "kind": kind,
        "contentType": content_type,
        "byteSize": byte_size,
        "durationS": duration_s,
        "score": score,
        "loudness": loudness,
        "likeness": likeness,
        "loudnessLufs": loudness_lufs,
        "overSpeechLu": over_speech_lu,
        "calibrated": calibrated,
        "clientTakeId": client_take_id,
        "createdAt": created_at.isoformat(),
        "expiresAt": expires_at.isoformat(),
        "audioUrl": f"/api/clips/{clip_id}/audio",
        # storage_key stays server-side; the browser only needs audioUrl.
        "_storageKey": storage_key,
    }


def _public_clip(row: tuple) -> dict:
    body = _clip_json(row)
    body.pop("_storageKey", None)
    return body


def _float(meta: dict, key: str) -> float:
    try:
        return float(meta[key])
    except (KeyError, TypeError, ValueError) as err:
        raise ClipError(400, f"meta.{key} must be a number.") from err


def _parse_meta(handler: BaseHTTPRequestHandler) -> dict:
    raw = handler.headers.get(META_HEADER, "")
    if not raw:
        raise ClipError(400, f"Send clip metadata in the {META_HEADER} header.")
    if len(raw.encode()) > MAX_META_BYTES:
        raise ClipError(400, "Clip metadata is too large.")
    try:
        meta = json.loads(raw)
    except json.JSONDecodeError as err:
        raise ClipError(400, "Clip metadata must be JSON.") from err
    if not isinstance(meta, dict):
        raise ClipError(400, "Clip metadata must be a JSON object.")
    return meta


def _content_type(handler: BaseHTTPRequestHandler, meta: dict) -> str:
    declared = (meta.get("contentType") or handler.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if declared not in ALLOWED_TYPES:
        raise ClipError(400, f"Unsupported audio type {declared!r}. Use webm, m4a, ogg, or wav.")
    return declared


def create_clip(handler: BaseHTTPRequestHandler) -> dict:
    user = accounts.require_user(accounts.session_token(handler))
    meta = _parse_meta(handler)
    content_type = _content_type(handler, meta)
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError as err:
        raise ClipError(400, "Content-Length must be an integer.") from err
    if length <= 0 or length > MAX_AUDIO_BYTES:
        raise ClipError(400, "Audio body must be between 1 byte and 12 MB.")

    kind = str(meta.get("kind") or "solo")
    if kind not in ("solo", "duel"):
        raise ClipError(400, "kind must be solo or duel.")

    score = _float(meta, "score")
    loudness = _float(meta, "loudness")
    likeness = _float(meta, "likeness")
    loudness_lufs = float(meta["loudnessLufs"]) if meta.get("loudnessLufs") is not None else None
    over_speech_lu = float(meta["overSpeechLu"]) if meta.get("overSpeechLu") is not None else None
    duration_s = float(meta["durationS"]) if meta.get("durationS") is not None else None
    calibrated = bool(meta.get("calibrated", False))
    client_take_id = meta.get("clientTakeId")
    if client_take_id is not None:
        try:
            client_take_id = int(client_take_id)
        except (TypeError, ValueError) as err:
            raise ClipError(400, "clientTakeId must be an integer.") from err

    audio = handler.rfile.read(length)
    if len(audio) != length:
        raise ClipError(400, "Body shorter than Content-Length.")

    clip_id = uuid.uuid4()
    ext = ALLOWED_TYPES[content_type]
    storage_key = f"{user['id']}/{clip_id}.{ext}"
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=CLIP_DAYS)

    storage = get_storage()
    storage.put(storage_key, audio, content_type)

    try:
        with accounts.connect() as conn:
            row = conn.execute(
                f"""
                INSERT INTO clips (
                    id, user_id, kind, storage_key, content_type, byte_size, duration_s,
                    score, loudness, likeness, loudness_lufs, over_speech_lu, calibrated,
                    client_take_id, created_at, expires_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
                )
                RETURNING {_CLIP_COLUMNS}
                """,
                (
                    clip_id,
                    user["id"],
                    kind,
                    storage_key,
                    content_type,
                    length,
                    duration_s,
                    score,
                    loudness,
                    likeness,
                    loudness_lufs,
                    over_speech_lu,
                    calibrated,
                    client_take_id,
                    now,
                    expires,
                ),
            ).fetchone()
            # A take that failed the camera check is kept (training data) but never counts as a best.
            if kind == "solo" and not meta.get("foul"):
                conn.execute(
                    """
                    INSERT INTO solo_bests (user_id, score, loudness, likeness, clip_id, taken_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (user_id) DO UPDATE SET
                        score = EXCLUDED.score,
                        loudness = EXCLUDED.loudness,
                        likeness = EXCLUDED.likeness,
                        clip_id = EXCLUDED.clip_id,
                        taken_at = EXCLUDED.taken_at
                    WHERE solo_bests.score < EXCLUDED.score
                    """,
                    (user["id"], score, loudness, likeness, clip_id, now),
                )
                lb.upsert_user(
                    conn,
                    user["id"],
                    user["displayName"],
                    user["elo"],
                    user["wins"],
                    user["losses"],
                )
                lb.set_best_solo(conn, user["id"], score)
            conn.commit()
    except accounts.AccountError:
        storage.delete(storage_key)
        raise
    except Exception:
        storage.delete(storage_key)
        raise

    return _public_clip(row)


def _wav(samples: np.ndarray, sr: int) -> bytes:
    """Float samples (-1..1) as a 16-bit mono WAV."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sr)
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def save_duel_take(user_id: str, samples: np.ndarray, sr: int, result: dict, score: float) -> None:
    """Keep a duel round's take on the player's account (kind 'duel'), in the background so the
    upload doesn't hold up the single-threaded server. score is the round score (0 after a foul)."""

    def run() -> None:
        clip_id = uuid.uuid4()
        key = f"{user_id}/{clip_id}.wav"
        audio = _wav(samples, sr)
        storage = get_storage()
        try:
            storage.put(key, audio, "audio/wav")
            now = datetime.now(timezone.utc)
            with accounts.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO clips (
                        id, user_id, kind, storage_key, content_type, byte_size, duration_s,
                        score, loudness, likeness, loudness_lufs, over_speech_lu, calibrated,
                        created_at, expires_at
                    ) VALUES (%s, %s, 'duel', %s, 'audio/wav', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        clip_id, user_id, key, len(audio), result["duration_s"],
                        score, result["loudness"], result["likeness"], result["loudness_lufs"],
                        result["over_speech_lu"], result["calibrated"], now, now + timedelta(days=CLIP_DAYS),
                    ),
                )
                conn.commit()
        except Exception as err:  # a lost recording must never break the duel
            print(f"Couldn't save duel clip: {err}", file=sys.stderr)
            storage.delete(key)

    threading.Thread(target=run, daemon=True).start()


def list_clips(handler: BaseHTTPRequestHandler) -> dict:
    user = accounts.require_user(accounts.session_token(handler))
    query = parse_qs(urlparse(handler.path).query)
    kind = (query.get("kind") or ["solo"])[0]
    if kind not in ("solo", "duel"):
        raise ClipError(400, "kind must be solo or duel.")
    try:
        limit = min(max(int((query.get("limit") or ["10"])[0]), 1), 50)
    except ValueError as err:
        raise ClipError(400, "limit must be an integer.") from err

    with accounts.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {_CLIP_COLUMNS}
            FROM clips
            WHERE user_id = %s AND kind = %s AND expires_at > now()
            ORDER BY score DESC, created_at DESC
            LIMIT %s
            """,
            (user["id"], kind, limit),
        ).fetchall()
    return {"clips": [_public_clip(row) for row in rows]}


def get_clip_meta(handler: BaseHTTPRequestHandler, clip_id: str) -> dict:
    user = accounts.require_user(accounts.session_token(handler))
    row = _owned_clip(user["id"], clip_id)
    return _public_clip(row)


def get_clip_audio(handler: BaseHTTPRequestHandler, clip_id: str) -> tuple[bytes, str]:
    user = accounts.require_user(accounts.session_token(handler))
    row = _owned_clip(user["id"], clip_id)
    storage_key = row[3]
    try:
        return get_storage().open(storage_key)
    except FileNotFoundError as err:
        raise ClipError(404, "Audio file is missing from storage.") from err


_UUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.I,
)


def _owned_clip(user_id: str, clip_id: str) -> tuple:
    if not _UUID.fullmatch(clip_id):
        raise ClipError(404, "Clip not found.")
    with accounts.connect() as conn:
        row = conn.execute(
            f"""
            SELECT {_CLIP_COLUMNS}
            FROM clips
            WHERE id = %s AND user_id = %s AND expires_at > now()
            """,
            (clip_id, user_id),
        ).fetchone()
    if row is None:
        raise ClipError(404, "Clip not found.")
    return row


# Admin review: every stored solo clip, from every player, with a manual score.


def _require_admin(handler: BaseHTTPRequestHandler) -> dict:
    user = accounts.require_user(accounts.session_token(handler))
    if not accounts.is_admin(user["email"]):
        raise ClipError(403, "Admins only.")
    return user


# What a reviewer says a clip is. Training data for the likeness model (export_clips.py).
LABELS = ("bark", "not_bark", "unusable")


def admin_list() -> dict:
    """shortcut: returns every clip (solo and duel) in one response; page it if there are many thousands."""
    with accounts.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {", ".join("c." + col.strip() for col in _CLIP_COLUMNS.split(","))},
                   c.manual_score, c.reviewed_at, u.username, u.display_name, c.label
            FROM clips c JOIN users u ON u.id = c.user_id
            ORDER BY c.created_at DESC
            """
        ).fetchall()
    out = []
    for row in rows:
        clip = _public_clip(row[:16])
        manual, reviewed_at, username, display_name, label = row[16:]
        clip.update(
            audioUrl=f"/api/admin/clips/{clip['id']}/audio",
            label=label,
            manualScore=manual,
            reviewedAt=reviewed_at.isoformat() if reviewed_at else None,
            username=username,
            displayName=display_name,
        )
        out.append(clip)
    return {"clips": out}


def admin_audio(clip_id: str) -> tuple[bytes, str]:
    if not _UUID.fullmatch(clip_id):
        raise ClipError(404, "Clip not found.")
    with accounts.connect() as conn:
        row = conn.execute("SELECT storage_key FROM clips WHERE id = %s", (clip_id,)).fetchone()
    if row is None:
        raise ClipError(404, "Clip not found.")
    try:
        return get_storage().open(row[0])
    except FileNotFoundError as err:
        raise ClipError(404, "Audio file is missing from storage.") from err


def admin_review(clip_id: str, body: dict) -> dict:
    """{"label": one of LABELS or null, "manualScore": 0..1 or null} replaces both; both null clears the review."""
    if not _UUID.fullmatch(clip_id):
        raise ClipError(404, "Clip not found.")
    label = body.get("label")
    if label is not None and label not in LABELS:
        raise ClipError(400, f"label must be one of {', '.join(LABELS)}, or null.")
    score = body.get("manualScore")
    if score is not None:
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
            raise ClipError(400, "manualScore must be a number from 0 to 1, or null.")
        score = float(score)
    with accounts.connect() as conn:
        row = conn.execute(
            """
            UPDATE clips SET label = %(label)s, manual_score = %(score)s,
                reviewed_at = CASE WHEN %(label)s::text IS NULL AND %(score)s::real IS NULL THEN NULL ELSE now() END
            WHERE id = %(id)s RETURNING label, manual_score, reviewed_at
            """,
            {"label": label, "score": score, "id": clip_id},
        ).fetchone()
        conn.commit()
    if row is None:
        raise ClipError(404, "Clip not found.")
    return {"label": row[0], "manualScore": row[1], "reviewedAt": row[2].isoformat() if row[2] else None}


def handle_admin(handler: BaseHTTPRequestHandler, method: str) -> None:
    """GET /api/admin/clips, GET /api/admin/clips/<id>/audio, PATCH /api/admin/clips/<id> {"label", "manualScore"}."""
    path = urlparse(handler.path).path
    try:
        _require_admin(handler)
        audio = re.fullmatch(r"/api/admin/clips/([^/]+)/audio", path)
        one = re.fullmatch(r"/api/admin/clips/([^/]+)", path)
        if method == "GET" and path == "/api/admin/clips":
            handler._send_json(200, admin_list())
        elif method == "GET" and audio:
            data, content_type = admin_audio(audio.group(1))
            handler._send_bytes(200, data, content_type)
        elif method == "PATCH" and one:
            handler._send_json(200, admin_review(one.group(1), accounts._read_json(handler)))
        else:
            handler._send_json(404, {"error": "Not found"})
    except (ClipError, accounts.AccountError) as err:
        handler._send_json(err.status, {"error": err.message})
    except Exception as err:
        handler._send_json(500, {"error": str(err)})


def handle(handler: BaseHTTPRequestHandler, method: str) -> None:
    """Dispatch clip routes. Audio responses use handler._send_bytes."""
    path = urlparse(handler.path).path
    try:
        if method == "POST" and path == "/api/clips":
            handler._send_json(201, {"clip": create_clip(handler)})
            return
        if method == "GET" and path == "/api/clips":
            handler._send_json(200, list_clips(handler))
            return
        audio = re.fullmatch(r"/api/clips/([^/]+)/audio", path)
        if method == "GET" and audio:
            data, content_type = get_clip_audio(handler, audio.group(1))
            handler._send_bytes(200, data, content_type)
            return
        meta = re.fullmatch(r"/api/clips/([^/]+)", path)
        if method == "GET" and meta:
            handler._send_json(200, {"clip": get_clip_meta(handler, meta.group(1))})
            return
        handler._send_json(404, {"error": "Not found"})
    except ClipError as err:
        handler._send_json(err.status, {"error": err.message})
    except accounts.AccountError as err:
        handler._send_json(err.status, {"error": err.message})
    except Exception as err:
        handler._send_json(500, {"error": str(err)})
