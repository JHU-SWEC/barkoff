"""Tiny local HTTP server: scoring for the recorder, accounts and clips, plus the ranked duel API.

Usage:
    python server.py            # listens on http://localhost:8000

POST /api/score?sr=48000[&noise_lufs=-58.2&speech_lufs=-27.5]
    Body: raw mono float32 little-endian samples in [-1, 1], at the take's
    own sample rate. Not resampled to 16 kHz: loudness weights the range
    above 8 kHz that a 16 kHz copy would drop. likeness.py resamples itself.
    The browser decodes the take itself, so no FFmpeg is needed.
    noise_lufs and speech_lufs are the player's calibration; without them
    loudness is scored against a typical speaking voice.
    Returns JSON: score.py's numbers plus the top YAMNet classes:
        {"score", "loudness", "likeness", "loudness_lufs", "over_speech_lu",
         "duration_s", "calibrated", "top": [{"name", "score"}, ...]}
    score is 0.7 x loudness + 0.3 x likeness when likeness reaches scoring_config.LIKENESS_GATE, else 0.

Accounts (accounts.py; need Postgres and DATABASE_URL, session in an HttpOnly cookie):
    POST   /api/register  {"email", "password", "displayName"}
    POST   /api/login     {"email", "password"}
    POST   /api/login/oauth  {"accessToken"}  a Supabase Auth token from Google or Apple sign-in
    POST   /api/logout
    GET    /api/me        -> {"account": {...} | null}
    PATCH  /api/me        {"displayName"}

Clips (clips.py, signed in):
    POST   /api/clips     Header X-Barkoff-Meta: JSON score fields + contentType
                          Body: raw audio bytes (webm/m4a/...), stored via storage.get_storage()
    GET    /api/clips, /api/clips/<id>, /api/clips/<id>/audio

Clip review (clips.py, accounts in ADMIN_EMAILS only):
    GET    /api/admin/clips                every clip (solo and duel), newest first
    GET    /api/admin/clips/<id>/audio
    PATCH  /api/admin/clips/<id>           {"label": bark|not_bark|unusable|null, "manualScore": 0..1|null}
    GET    /api/admin/training, POST /api/admin/training, POST /api/admin/training/<id>/activate,
    POST   /api/admin/training/off         train and switch the likeness model (training.py)

GET /api/leaderboard?limit=50   accounts by Elo (leaderboard.py, public)

Duels (see duels.py for the round timeline; all times are server epoch seconds,
and every duel response carries server_now so clients can sync their clocks):
    POST   /api/players                 {"id", "name", "dog"} -> player. Signed in: the account's
                                        id, name, Elo and record (body id and name ignored).
                                        Guests: id must start with "guest-", Elo 1200.
    POST   /api/queue?player_id=        join the ranked queue -> queue status
                                        (accounts only when DATABASE_URL is set; guests can practice)
    GET    /api/queue?player_id=        poll ~1/s -> {"status": "waiting", "window", ...}
                                        or {"status": "matched", "duel_id"}
    DELETE /api/queue?player_id=        leave the queue
    POST   /api/duels/forfeit?player_id=   leave an unfinished duel (the opponent wins)
    POST   /api/duels/bot?player_id=&level=easy|normal|hard
                                        unranked practice duel against a bot -> {"duel_id"}
    GET    /api/duels/<id>?player_id=   the duel as that player sees it
    POST   /api/duels/<id>/rounds/<n>?player_id=&sr=&position=[&noise_lufs=&speech_lufs=]
                                        a round's take, same body as /api/score;
                                        position is the camera verdict ("ok" or a foul)
    GET    /api/matches?limit=20        the signed-in player's recent ranked duels (matches.py)

Friends (friends.py, signed in): GET/POST /api/friends, POST /api/friends/<id>/accept,
DELETE /api/friends/<id>.

Friend challenges (accounts only; both must be friends):
    GET    /api/challenges?player_id=   -> {"incoming": [...], "outgoing": {..., "duel_id"} | null}
    POST   /api/challenges?player_id=   {"friend_id", "rated"} challenge a friend (open 60 s)
    POST   /api/challenges/<id>/accept?player_id=   -> {"status": "matched", "duel_id"}
    DELETE /api/challenges/<id>?player_id=          withdraw or decline

Face cam (WebRTC between the two browsers; this server only passes messages):
    POST   /api/duels/<id>/face?player_id=&on=1|0   your face cam switch
    POST   /api/duels/<id>/signal?player_id=  {"kind": "offer"|"answer"|"ice", "data"}
    GET    /api/duels/<id>/signal?player_id=&after=N  messages from the opponent after seq N

An account's player_id is its user id and only works with that account's session
cookie. Duels run in memory; a ranked duel's result is saved to Postgres when it
ends, so account ratings survive a restart. Guest ratings don't.

Standard library only (plus likeness.py's own deps and psycopg for accounts/clips). Single-threaded on
purpose: the TFLite interpreter is shared and not safe to call concurrently,
and it keeps duel state free of locks.
"""

import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

import accounts
import clips
import friends
import leaderboard
import likeness
import matches
import score as scorer
import training
from duels import Arena, DuelError, bark_from_score
from loudness import Calibration
from profanity import is_profane

# A container sets HOST=0.0.0.0 and the platform's PORT.
HOST = os.environ.get("HOST", "localhost")
PORT = int(os.environ.get("PORT", "8000"))

# 60 s of 48 kHz float32 is ~11.5 MB; anything bigger is not a bark take.
MAX_BODY_BYTES = 12 * 1024 * 1024
TOP_K = 5
PLAYER_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_NAME = 24
DUEL_ROUND = re.compile(r"^/api/duels/([A-Za-z0-9_-]+)/rounds/(\d+)$")
DUEL = re.compile(r"^/api/duels/([A-Za-z0-9_-]+)$")
DUEL_FACE = re.compile(r"^/api/duels/([A-Za-z0-9_-]+)/face$")
DUEL_SIGNAL = re.compile(r"^/api/duels/([A-Za-z0-9_-]+)/signal$")
CHALLENGE = re.compile(r"^/api/challenges/([A-Za-z0-9_-]+)(/accept)?$")
MAX_SIGNAL_BYTES = 16 * 1024  # an SDP offer is a few KB

GUEST_PREFIX = "guest-"
# With Postgres configured, ranked duels are between accounts so every rating is saved.
ACCOUNTS = bool(os.environ.get("DATABASE_URL", "").strip())


def save_ranked(duel, arena) -> None:
    if any(pid.startswith(GUEST_PREFIX) for pid in duel.players):
        return
    try:
        matches.save_duel(duel, arena)
    except Exception as err:  # the duel is over either way; don't fail the player's request
        print(f"Could not save duel {duel.id}: {err}", file=sys.stderr)


arena = Arena(on_ranked_finish=save_ranked)

# Session token -> (user id, checked at). Duel polls come twice a second; this keeps them off the DB.
# shortcut: a logged-out session can keep polling a duel for up to SESSION_CACHE_S; invalidate on logout if that matters.
SESSION_CACHE_S = 30.0
_session_ids: dict[str, tuple[str, float]] = {}


class BadRequest(Exception):
    pass


class NotFound(Exception):
    pass


class Unauthorized(Exception):
    pass


def score(audio: np.ndarray, sr: int, calibration: Calibration | None) -> dict:
    """score.py's result for the take, plus the top YAMNet classes."""
    mean_scores = likeness.frame_scores(audio, sr).mean(axis=0)
    names = likeness.class_names()
    top = [
        {"name": names[i], "score": float(mean_scores[i])}
        for i in np.argsort(mean_scores)[::-1][:TOP_K]
    ]
    return {**scorer.score(audio, sr, calibration), "top": top}


def parse_calibration(query: dict) -> Calibration | None:
    """Both levels or neither; a half calibration is a client bug, not a default."""
    noise, speech = query.get("noise_lufs"), query.get("speech_lufs")
    if noise is None and speech is None:
        return None
    if noise is None or speech is None:
        raise ValueError("Send both noise_lufs and speech_lufs, or neither")
    return Calibration(float(noise[0]), float(speech[0]))


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, body: dict | list, headers: dict | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, status: int, data: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:
        # Duel clients poll every second; only log what isn't a poll.
        if self.command != "GET":
            super().log_message(format, *args)

    def _handle(self, method: str) -> None:
        url = urlparse(self.path)
        if self._account_route(method, url.path):
            return
        query = parse_qs(url.query)
        try:
            self._send_json(200, self._route(method, url.path, query))
        except BadRequest as err:
            self._send_json(400, {"error": str(err)})
        except DuelError as err:
            self._send_json(409, {"error": str(err)})
        except Unauthorized as err:
            self._send_json(401, {"error": str(err)})
        except NotFound as err:
            self._send_json(404, {"error": str(err)})
        except Exception as err:  # report model errors to the page instead of dropping the connection
            self._send_json(500, {"error": str(err)})

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def _account_route(self, method: str, path: str) -> bool:
        """Accounts, clips and the leaderboard write their own responses."""
        actions = {
            ("GET", "/api/me"): "me",
            ("PATCH", "/api/me"): "profile",
            ("POST", "/api/register"): "register",
            ("POST", "/api/login"): "login",
            ("POST", "/api/login/oauth"): "oauth",
            ("POST", "/api/logout"): "logout",
        }
        if (method, path) in actions:
            accounts.handle(self, actions[method, path])
        elif path == "/api/leaderboard" and method == "GET":
            leaderboard.handle(self)
        elif path == "/api/friends" or path.startswith("/api/friends/"):
            friends.handle(self, method)
        elif path == "/api/matches" and method == "GET":
            matches.handle(self)
        elif (path == "/api/clips" and method in ("GET", "POST")) or (path.startswith("/api/clips/") and method == "GET"):
            clips.handle(self, method)
        elif path.startswith("/api/admin/clips"):
            clips.handle_admin(self, method)
        elif path.startswith("/api/admin/training"):
            training.handle(self, method)
        else:
            return False
        return True

    def _route(self, method: str, path: str, query: dict) -> dict | list:
        now = time.time()
        if path == "/api/score" and method == "POST":
            audio, sr = self._read_audio(query)
            return score(audio, sr, parse_calibration_or_400(query))
        if path == "/api/players" and method == "POST":
            body = self._read_json()
            dog = str(body.get("dog", "shiba"))[:24]
            user = self._user()
            if user is None:
                pid = player_id(body.get("id"))
                if not pid.startswith(GUEST_PREFIX):
                    raise Unauthorized("Sign in again to play as your account.")
                return arena.register(pid, player_name(body.get("name")), dog).public()
            player = arena.register(user["id"], user["displayName"], dog)
            # The account is the source of truth for rating and record.
            player.elo, player.wins, player.losses = user["elo"], user["wins"], user["losses"]
            return player.public()
        if path == "/api/queue":
            pid = self._player(query)
            if method == "POST":
                if ACCOUNTS and pid.startswith(GUEST_PREFIX):
                    raise Unauthorized("Sign in to play ranked. Guests can practice against a bot.")
                return arena.join_queue(pid, now)
            if method == "GET":
                return arena.queue_status(pid, now)
            if method == "DELETE":
                arena.leave_queue(pid)
                return {"status": "idle"}
        if path == "/api/duels/forfeit" and method == "POST":
            arena.forfeit(self._player(query), now)
            return {"status": "idle"}
        if path == "/api/duels/bot" and method == "POST":
            pid = self._player(query)
            return arena.start_bot_duel(pid, query.get("level", ["normal"])[0], now)
        if path == "/api/challenges":
            pid = self._account_player(query)
            if method == "GET":
                return arena.challenges_for(pid, now)
            if method == "POST":
                body = self._read_json()
                friend = player_id(body.get("friend_id"))
                if not friends.are_friends(pid, friend):
                    raise DuelError("You can only challenge friends.")
                return arena.challenge(pid, friend, bool(body.get("rated")), now)
        if m := CHALLENGE.match(path):
            pid = self._account_player(query)
            if method == "POST" and m[2]:
                return arena.accept_challenge(m[1], pid, now)
            if method == "DELETE" and not m[2]:
                arena.cancel_challenge(m[1], pid)
                return arena.challenges_for(pid, now)
        if (m := DUEL_FACE.match(path)) and method == "POST":
            arena.set_face(m[1], self._player(query), query.get("on", ["0"])[0] == "1")
            return {"ok": True}
        if m := DUEL_SIGNAL.match(path):
            pid = self._player(query)
            if method == "POST":
                body = self._read_json(MAX_SIGNAL_BYTES)
                arena.send_signal(m[1], pid, str(body.get("kind")), body.get("data"))
                return {"ok": True}
            if method == "GET":
                try:
                    after = int(query.get("after", ["0"])[0])
                except ValueError as err:
                    raise BadRequest("after must be an integer") from err
                return {"signals": arena.signals_for(m[1], pid, after)}
        if (m := DUEL.match(path)) and method == "GET":
            return arena.duel_view(m[1], self._player(query), now)
        if (m := DUEL_ROUND.match(path)) and method == "POST":
            pid = self._player(query)
            audio, sr = self._read_audio(query)
            # The same numbers as /api/score, top classes included, so results can say what was heard.
            result = score(audio, sr, parse_calibration_or_400(query))
            bark = bark_from_score(result, query.get("position", ["unchecked"])[0])
            # Scoring takes a moment: judge the deadline by when the take arrived.
            view = arena.submit(m[1], pid, int(m[2]), bark, now)
            if ACCOUNTS and not pid.startswith(GUEST_PREFIX):
                clips.save_duel_take(pid, audio, sr, result, bark.score)
            return view
        raise NotFound("Not found")

    def _user(self) -> dict | None:
        """The signed-in account, or None for a guest (or when Postgres is down)."""
        try:
            return accounts.current_user(accounts.session_token(self))
        except accounts.AccountError:
            return None

    def _player(self, query: dict) -> str:
        """The player_id this request acts for. An account id needs that account's session."""
        pid = player_id(query.get("player_id", [None])[0])
        if not pid.startswith(GUEST_PREFIX) and self._user_id() != pid:
            raise Unauthorized("Sign in again to keep playing.")
        return pid

    def _user_id(self) -> str | None:
        token = accounts.session_token(self)
        if not token:
            return None
        cached = _session_ids.get(token)
        if cached and time.time() - cached[1] < SESSION_CACHE_S:
            return cached[0]
        user = self._user()
        if user is None:
            _session_ids.pop(token, None)
            return None
        _session_ids[token] = (user["id"], time.time())
        return user["id"]

    def _account_player(self, query: dict) -> str:
        pid = self._player(query)
        if pid.startswith(GUEST_PREFIX):
            raise Unauthorized("Sign in to challenge friends.")
        return pid

    def _read_json(self, limit: int = 4096) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if not 0 < length <= limit:
            raise BadRequest("Send a small JSON body")
        try:
            body = json.loads(self.rfile.read(length))
        except json.JSONDecodeError as err:
            raise BadRequest("Body must be JSON") from err
        if not isinstance(body, dict):
            raise BadRequest("Body must be a JSON object")
        return body

    def _read_audio(self, query: dict) -> tuple[np.ndarray, int]:
        try:
            sr = int(query.get("sr", ["16000"])[0])
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as err:
            raise BadRequest("sr and Content-Length must be integers") from err
        if not 8000 <= sr <= 192000:
            raise BadRequest(f"Unsupported sample rate {sr}")
        if length <= 0 or length % 4 or length > MAX_BODY_BYTES:
            raise BadRequest("Body must be non-empty float32 samples, at most 12 MB")
        return np.frombuffer(self.rfile.read(length), dtype="<f4"), sr


def parse_calibration_or_400(query: dict) -> Calibration | None:
    try:
        return parse_calibration(query)
    except ValueError as err:
        raise BadRequest(str(err)) from err


def player_id(value: object) -> str:
    if not isinstance(value, str) or not PLAYER_ID.match(value):
        raise BadRequest("player_id must be 8-64 letters, digits, - or _")
    return value


def player_name(value: object) -> str:
    name = " ".join(str(value or "").split())[:MAX_NAME]
    if not name:
        raise BadRequest("Pick a name")
    if is_profane(name):
        raise BadRequest("That name isn't allowed. Pick another.")
    return name


def main() -> None:
    # Load the model before the first request so scoring a take is quick.
    likeness.dog_class_indices()
    likeness.frame_length()
    likeness.reference_embeddings()
    if ACCOUNTS:
        try:
            training.load_active()
        except Exception as err:  # no migration yet, or the DB is down: score with the pretrained likeness
            print(f"No trained likeness model loaded: {err}", file=sys.stderr)
    print(f"Scoring and duel server on http://{HOST}:{PORT}")
    HTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
