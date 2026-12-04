"""Friends: requests by username or email, accepting, removing. All routes need a signed-in player.

    GET    /api/friends                  -> {"friends": [...], "incoming": [...]}
    GET    /api/friends/suggestions      -> {"suggestions": [...]}  quick add: up to 10, most mutual friends first
    POST   /api/friends  {"query"}       "@username", "username" or an email: send a request
    POST   /api/friends/<user_id>/accept accept their request
    DELETE /api/friends/<user_id>        decline a request, or remove a friend

Adding by email never says whether that email has an account, and your own
pending requests aren't listed, so the API can't be used to look up who has
signed up with an address. A request to someone who already asked you is
accepted straight away.
"""

from __future__ import annotations

import re
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse

import accounts

_PLAYER = "u.id, u.username, u.display_name, u.elo"
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
EMAIL_SENT = "If that email has an account, they'll get your request."


def _player(row) -> dict:
    user_id, username, display_name, elo = row
    return {"id": str(user_id), "username": username, "displayName": display_name, "elo": elo}


def listing(user_id: str) -> dict:
    with accounts.connect() as conn:
        friends = conn.execute(
            f"""
            SELECT {_PLAYER} FROM friendships f
            JOIN users u ON u.id = CASE WHEN f.requester_id = %(me)s THEN f.addressee_id ELSE f.requester_id END
            WHERE %(me)s IN (f.requester_id, f.addressee_id) AND f.status = 'accepted'
            ORDER BY u.display_name
            """,
            {"me": user_id},
        ).fetchall()
        incoming = conn.execute(
            f"""
            SELECT {_PLAYER} FROM friendships f JOIN users u ON u.id = f.requester_id
            WHERE f.addressee_id = %s AND f.status = 'pending'
            ORDER BY f.created_at DESC
            """,
            (user_id,),
        ).fetchall()
    return {"friends": [_player(r) for r in friends], "incoming": [_player(r) for r in incoming]}


SUGGESTIONS = 10


def suggestions(user_id: str, limit: int = SUGGESTIONS) -> list[dict]:
    """Players you have no friendship or request with, most mutual friends first, then the newest.

    shortcut: counts mutual friends for every account on each call; fine for thousands of players,
    precompute or cap the candidates if the app gets much bigger.
    """
    with accounts.connect() as conn:
        rows = conn.execute(
            f"""
            WITH linked AS (  -- friends and pending requests, either way
                SELECT CASE WHEN requester_id = %(me)s THEN addressee_id ELSE requester_id END AS id, status
                FROM friendships WHERE %(me)s IN (requester_id, addressee_id)
            ),
            mine AS (SELECT id FROM linked WHERE status = 'accepted')
            SELECT {_PLAYER},
                   (SELECT count(*) FROM friendships f
                    WHERE f.status = 'accepted' AND u.id IN (f.requester_id, f.addressee_id)
                      AND (CASE WHEN f.requester_id = u.id THEN f.addressee_id ELSE f.requester_id END)
                          IN (SELECT id FROM mine)) AS mutual
            FROM users u
            WHERE u.id <> %(me)s AND u.id NOT IN (SELECT id FROM linked)
            ORDER BY mutual DESC, u.created_at DESC
            LIMIT %(limit)s
            """,
            {"me": user_id, "limit": limit},
        ).fetchall()
    return [{**_player(r[:4]), "mutual": r[4]} for r in rows]


def request(user_id: str, query: str) -> dict:
    query = query.strip()
    by_email = "@" in query and not query.startswith("@")
    with accounts.connect() as conn:
        if by_email:
            email = accounts._clean_email(query)
            row = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()
        else:
            username = accounts.clean_username(query)
            row = conn.execute("SELECT id FROM users WHERE username = %s", (username,)).fetchone()
            if row is None:
                raise accounts.AccountError(404, "No player has that username.")
        if row is None:
            return {"message": EMAIL_SENT}
        them = str(row[0])
        if them == user_id:
            raise accounts.AccountError(400, "That's you.")
        existing = conn.execute(
            """
            SELECT requester_id, status FROM friendships
            WHERE (requester_id = %(me)s AND addressee_id = %(them)s)
               OR (requester_id = %(them)s AND addressee_id = %(me)s)
            """,
            {"me": user_id, "them": them},
        ).fetchone()
        if existing is None:
            conn.execute("INSERT INTO friendships (requester_id, addressee_id) VALUES (%s, %s)", (user_id, them))
        elif existing[1] == "pending" and str(existing[0]) == them:
            # They already asked you: that's a yes.
            conn.execute(
                "UPDATE friendships SET status = 'accepted' WHERE requester_id = %s AND addressee_id = %s",
                (them, user_id),
            )
        conn.commit()
    return {"message": EMAIL_SENT if by_email else "Request sent."}


def accept(user_id: str, other_id: str) -> None:
    with accounts.connect() as conn:
        done = conn.execute(
            """
            UPDATE friendships SET status = 'accepted'
            WHERE requester_id = %s AND addressee_id = %s AND status = 'pending'
            """,
            (other_id, user_id),
        ).rowcount
        conn.commit()
    if not done:
        raise accounts.AccountError(404, "No request from that player.")


def remove(user_id: str, other_id: str) -> None:
    with accounts.connect() as conn:
        conn.execute(
            """
            DELETE FROM friendships
            WHERE (requester_id = %(me)s AND addressee_id = %(them)s)
               OR (requester_id = %(them)s AND addressee_id = %(me)s)
            """,
            {"me": user_id, "them": other_id},
        )
        conn.commit()


def are_friends(a: str, b: str) -> bool:
    with accounts.connect() as conn:
        return conn.execute(
            """
            SELECT 1 FROM friendships WHERE status = 'accepted'
              AND ((requester_id = %(a)s AND addressee_id = %(b)s) OR (requester_id = %(b)s AND addressee_id = %(a)s))
            """,
            {"a": a, "b": b},
        ).fetchone() is not None


def handle(handler: BaseHTTPRequestHandler, method: str) -> None:
    try:
        user = accounts.require_user(accounts.session_token(handler))
        parts = urlparse(handler.path).path.strip("/").split("/")  # api, friends[, id[, accept]]
        if method == "GET" and parts[2:] == ["suggestions"]:
            return handler._send_json(200, {"suggestions": suggestions(user["id"])})
        other = parts[2] if len(parts) > 2 else None
        if other is not None and not _UUID.match(other):
            raise accounts.AccountError(404, "Not found")
        if method == "GET" and other is None:
            body = listing(user["id"])
        elif method == "POST" and other is None:
            body = request(user["id"], str(accounts._read_json(handler).get("query") or ""))
        elif method == "POST" and len(parts) == 4 and parts[3] == "accept":
            accept(user["id"], other)
            body = listing(user["id"])
        elif method == "DELETE" and len(parts) == 3:
            remove(user["id"], other)
            body = listing(user["id"])
        else:
            raise accounts.AccountError(404, "Not found")
        handler._send_json(200, body)
    except accounts.AccountError as err:
        handler._send_json(err.status, {"error": err.message})
    except Exception as err:
        handler._send_json(500, {"error": str(err)})
