"""Email accounts stored in Postgres.

The browser never talks to the database. It calls these routes on server.py,
which checks the password and sets an HttpOnly session cookie. DBeaver (or any
other SQL client) can read the same tables; it is an admin window, not the
way players sign in.

DATABASE_URL=postgresql://barkoff:barkoff@localhost:5432/barkoff
"""

from __future__ import annotations

import atexit
import hashlib
import hmac
import json
import os
import re
import secrets
import urllib.error
import urllib.request
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler

from profanity import is_profane, is_profane_email

try:
    import psycopg
    from psycopg import errors as pg_errors
    from psycopg_pool import ConnectionPool
except ImportError:  # scored takes still work if the driver was never installed
    psycopg = None
    pg_errors = None

# Imported lazily inside register/update to avoid a circular import at module load
# (leaderboard imports accounts.connect).

COOKIE = "barkoff_session"
SESSION_DAYS = 14
MAX_BODY = 8 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# scrypt parameters stored beside the hash so they can change later.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


class AccountError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt_hex, digest_hex = stored.split("$")
        if kind != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(bytes.fromhex(digest_hex)),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, bytes.fromhex(digest_hex))


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise AccountError(
            503,
            "Accounts need Postgres. Start it with docker compose up -d, then set DATABASE_URL.",
        )
    if psycopg is None:
        raise AccountError(503, "Accounts need psycopg and psycopg-pool. pip install -r backend/requirements.txt")
    return url


_pool_instance = None


def _pool():
    # Reuse connections: a hosted database (Supabase) costs a TLS handshake per new one.
    global _pool_instance
    if _pool_instance is None:
        _pool_instance = ConnectionPool(
            _database_url(), min_size=1, max_size=4, open=True, check=ConnectionPool.check_connection
        )
        atexit.register(_pool_instance.close)  # stop its worker threads cleanly on Ctrl-C
    return _pool_instance


@contextmanager
def _connect():
    """A pooled connection: commits if the block succeeds, rolls back if it raises."""
    pool = _pool()
    try:
        conn = pool.getconn(timeout=5)
    except Exception as err:
        raise AccountError(503, f"Could not reach Postgres: {err}") from err
    try:
        yield conn
        conn.commit()
    except BaseException:
        with suppress(Exception):  # a dead connection can't roll back; the pool discards it anyway
            conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def _user_json(row: tuple) -> dict:
    user_id, email, display_name, elo, wins, losses, username = row
    return {
        "id": str(user_id),
        "email": email,
        "username": username,
        "displayName": display_name,
        "elo": elo,
        "wins": wins,
        "losses": losses,
        "bestSoloScore": None,
        "admin": is_admin(email),
    }


# Order matters: other modules read row[0] (id), row[2] (name) and row[3:6] (elo, wins, losses).
_USER_COLUMNS = "id, email, display_name, elo, wins, losses, username"


def _clean_email(value: object) -> str:
    email = str(value or "").strip().lower()
    if not EMAIL_RE.fullmatch(email) or len(email) > 254:
        raise AccountError(400, "Enter a valid email address.")
    return email


def _clean_password(value: object) -> str:
    password = str(value or "")
    if len(password) < 8:
        raise AccountError(400, "Use at least 8 characters.")
    if len(password) > 200:
        raise AccountError(400, "That password is too long.")
    return password


def _clean_name(value: object) -> str:
    name = " ".join(str(value or "").split())
    if not 2 <= len(name) <= 24:
        raise AccountError(400, "Display name needs 2 to 24 characters.")
    if is_profane(name):
        raise AccountError(400, "That name isn't allowed. Pick another.")
    return name


USERNAME_RE = re.compile(r"^[a-z0-9_]{3,20}$")


def clean_username(value: object) -> str:
    """Unique handle for finding friends: 3-20 of a-z, 0-9 and _. A leading @ is ignored."""
    username = str(value or "").strip().removeprefix("@").lower()
    if not USERNAME_RE.fullmatch(username):
        raise AccountError(400, "Usernames are 3 to 20 letters, numbers or _.")
    if is_profane(username):
        raise AccountError(400, "That username isn't allowed. Pick another.")
    return username


def _taken(err: Exception) -> AccountError:
    """Turn a unique violation into the message for whichever field clashed."""
    if getattr(getattr(err, "diag", None), "constraint_name", "") == "users_username_key":
        return AccountError(409, "That username is taken.")
    return AccountError(409, "An account with that email already exists.")


def _free_username(conn, base: str) -> str:
    """A free username made from a name or email: its letters and digits, then a number."""
    stem = re.sub(r"[^a-z0-9_]", "", base.lower())[:15]
    if len(stem) < 3 or is_profane(stem):
        stem = "player"
    for _ in range(20):
        candidate = f"{stem}_{secrets.randbelow(10000):04d}"
        if conn.execute("SELECT 1 FROM users WHERE username = %s", (candidate,)).fetchone() is None:
            return candidate
    return f"player_{secrets.token_hex(6)}"


def _clean_new_email(value: object) -> str:
    """For new accounts only, so an existing account can always still sign in."""
    email = _clean_email(value)
    if is_profane_email(email):
        raise AccountError(400, "That email address isn't allowed here.")
    return email


def _read_json(handler: BaseHTTPRequestHandler) -> dict:
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError as err:
        raise AccountError(400, "Content-Length must be an integer.") from err
    if length <= 0 or length > MAX_BODY:
        raise AccountError(400, "Send a JSON body under 8 KB.")
    try:
        body = json.loads(handler.rfile.read(length))
    except json.JSONDecodeError as err:
        raise AccountError(400, "Body must be JSON.") from err
    if not isinstance(body, dict):
        raise AccountError(400, "Body must be a JSON object.")
    return body


def _cookie(handler: BaseHTTPRequestHandler) -> str | None:
    raw = handler.headers.get("Cookie", "")
    for part in raw.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value:
            return value
    return None


def _session_cookie(token: str) -> str:
    max_age = SESSION_DAYS * 24 * 60 * 60
    return f"{COOKIE}={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={max_age}"


def _clear_cookie() -> str:
    return f"{COOKIE}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def register(body: dict) -> tuple[dict, str]:
    email = _clean_new_email(body.get("email"))
    password = _clean_password(body.get("password"))
    display_name = _clean_name(body.get("displayName"))
    username = clean_username(body.get("username"))
    with _connect() as conn:
        try:
            row = conn.execute(
                f"""
                INSERT INTO users (email, password_hash, display_name, username)
                VALUES (%s, %s, %s, %s)
                RETURNING {_USER_COLUMNS}
                """,
                (email, hash_password(password), display_name, username),
            ).fetchone()
        except pg_errors.UniqueViolation as err:
            raise _taken(err) from err
        import leaderboard as lb

        lb.upsert_user(conn, row[0], row[2], row[3], row[4], row[5])
        token = _start_session(conn, row[0])
        conn.commit()
    return _user_json(row), token


# Google and Apple sign-in go through Supabase Auth: the browser comes back with a Supabase
# access token, the server asks Supabase who it belongs to, then issues its own session cookie.
OAUTH_PROVIDERS = {"google", "apple"}
NO_PASSWORD = "oauth"  # never matches verify_password, so these accounts can't sign in by password


def _supabase_user(access_token: str) -> dict:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise AccountError(503, "Google and Apple sign-in need SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY on the server.")
    req = urllib.request.Request(
        f"{url}/auth/v1/user", headers={"apikey": key, "Authorization": f"Bearer {access_token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read())
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise AccountError(401, "That sign-in expired. Try again.") from err
        raise AccountError(502, "Could not check the sign-in with Supabase.") from err
    except (urllib.error.URLError, TimeoutError) as err:
        raise AccountError(502, "Could not reach Supabase to check the sign-in.") from err


def _oauth_name(user: dict) -> str:
    meta = user.get("user_metadata") or {}
    raw = meta.get("full_name") or meta.get("name") or str(user.get("email") or "").split("@")[0]
    name = " ".join(str(raw).split())[:24]
    # The player can't pick their Google/Apple name, so a bad one becomes a neutral one (renamable on Profile).
    return name if len(name) >= 2 and not is_profane(name) else f"Player {1000 + secrets.randbelow(9000)}"


def oauth_login(body: dict, fetch_user=_supabase_user) -> tuple[dict, str]:
    access_token = str(body.get("accessToken") or "")
    if not access_token or len(access_token) > 8192:
        raise AccountError(400, "Missing sign-in token.")
    user = fetch_user(access_token)
    # Only identities Google or Apple vouched for; a bare Supabase email signup doesn't count.
    if not set((user.get("app_metadata") or {}).get("providers") or []) & OAUTH_PROVIDERS:
        raise AccountError(403, "Sign in with Google or Apple.")
    if not user.get("email") or not user.get("email_confirmed_at"):
        raise AccountError(403, "Your Google or Apple account didn't share a verified email.")
    email = _clean_email(user["email"])
    with _connect() as conn:
        row = conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE supabase_user_id = %s", (user["id"],)
        ).fetchone()
        if row is None:
            # Same verified email as a password account: link them, so one player keeps one rating.
            row = conn.execute(
                f"""
                UPDATE users SET supabase_user_id = %s
                WHERE email = %s AND supabase_user_id IS NULL
                RETURNING {_USER_COLUMNS}
                """,
                (user["id"], email),
            ).fetchone()
        if row is None:
            _clean_new_email(email)
            try:
                row = conn.execute(
                    f"""
                    INSERT INTO users (email, password_hash, display_name, supabase_user_id, username)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING {_USER_COLUMNS}
                    """,
                    (email, NO_PASSWORD, name := _oauth_name(user), user["id"], _free_username(conn, name)),
                ).fetchone()
            except pg_errors.UniqueViolation as err:
                raise AccountError(409, "That email is already linked to a different sign-in.") from err
            import leaderboard as lb

            lb.upsert_user(conn, row[0], row[2], row[3], row[4], row[5])
        token = _start_session(conn, row[0])
        conn.commit()
    account = current_user(token)
    if account is None:
        raise AccountError(500, "Session was created but could not be loaded.")
    return account, token


def login(body: dict) -> tuple[dict, str]:
    email = _clean_email(body.get("email"))
    password = str(body.get("password") or "")
    with _connect() as conn:
        row = conn.execute(
            f"SELECT {_USER_COLUMNS}, password_hash FROM users WHERE email = %s",
            (email,),
        ).fetchone()
        if row is None or not verify_password(password, row[-1]):
            raise AccountError(401, "Email or password is wrong.")
        token = _start_session(conn, row[0])
        conn.commit()
    account = current_user(token)
    if account is None:
        raise AccountError(500, "Session was created but could not be loaded.")
    return account, token


def _start_session(conn, user_id) -> str:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    conn.execute(
        "INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
        (user_id, _token_hash(token), expires),
    )
    return token


def session_token(handler: BaseHTTPRequestHandler) -> str | None:
    """Public wrapper so other route modules can read the session cookie."""
    return _cookie(handler)


def require_user(token: str | None) -> dict:
    user = current_user(token)
    if user is None:
        raise AccountError(401, "Sign in first.")
    return user


def connect():
    """Shared Postgres connection for account-backed features (clips, etc.)."""
    return _connect()


def current_user(token: str | None) -> dict | None:
    if not token:
        return None
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT users.id, users.email, users.display_name, users.elo, users.wins, users.losses,
                   users.username, solo_bests.score
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            LEFT JOIN solo_bests ON solo_bests.user_id = users.id
            WHERE sessions.token_hash = %s AND sessions.expires_at > now()
            """,
            (_token_hash(token),),
        ).fetchone()
    if row is None:
        return None
    account = _user_json(row[:-1])
    account["bestSoloScore"] = row[-1]
    return account


def is_admin(email: str) -> bool:
    """Admins are listed by email in ADMIN_EMAILS (comma separated). They can review every solo clip."""
    admins = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
    return email.lower() in admins


def logout(token: str | None) -> None:
    if not token:
        return
    with _connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_token_hash(token),))
        conn.commit()


def update_profile(token: str | None, body: dict) -> dict:
    if not token:
        raise AccountError(401, "Sign in first.")
    # Either field may be sent; the one left out keeps its value.
    display_name = _clean_name(body["displayName"]) if "displayName" in body else None
    username = clean_username(body["username"]) if "username" in body else None
    if display_name is None and username is None:
        raise AccountError(400, "Send a displayName or a username.")
    with _connect() as conn:
        try:
            row = conn.execute(
                f"""
                UPDATE users SET display_name = COALESCE(%s, display_name), username = COALESCE(%s, username)
                WHERE id = (
                    SELECT user_id FROM sessions
                    WHERE token_hash = %s AND expires_at > now()
                )
                RETURNING {_USER_COLUMNS}
                """,
                (display_name, username, _token_hash(token)),
            ).fetchone()
        except pg_errors.UniqueViolation as err:
            raise _taken(err) from err
        if row is None:
            raise AccountError(401, "Sign in first.")
        import leaderboard as lb

        lb.upsert_user(conn, row[0], row[2], row[3], row[4], row[5])
        conn.commit()
    account = _user_json(row)
    # bestSoloScore is not in RETURNING; reload so the client stays consistent.
    return current_user(token) or account


def handle(handler: BaseHTTPRequestHandler, action: str) -> None:
    """Run one account route and write the JSON response on handler."""
    try:
        token = _cookie(handler)
        headers: dict[str, str] = {}
        if action == "me":
            body = {"account": current_user(token)}
            status = 200
        elif action == "logout":
            logout(token)
            body = {"ok": True}
            status = 200
            headers["Set-Cookie"] = _clear_cookie()
        else:
            payload = _read_json(handler)
            if action == "register":
                account, issued = register(payload)
            elif action == "oauth":
                account, issued = oauth_login(payload)
            elif action == "login":
                account, issued = login(payload)
            elif action == "profile":
                account = update_profile(token, payload)
                issued = None
            else:
                raise AccountError(404, "Not found")
            body = {"account": account}
            status = 200
            if issued is not None:
                headers["Set-Cookie"] = _session_cookie(issued)
    except AccountError as err:
        status, body, headers = err.status, {"error": err.message}, {}
    handler._send_json(status, body, headers)
