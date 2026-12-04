"""Ranked duel results in Postgres: the match, its rounds, and both players' new Elo.

    save_duel(duel, arena)   called by the arena when a ranked duel between two accounts ends
    GET /api/matches         the signed-in player's recent duels (handle)

The arena decides who won and the new ratings; this module only writes them down,
so users.elo, the leaderboard row and the match all agree.
"""

from __future__ import annotations

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

import accounts
import leaderboard


def save_duel(duel, arena) -> None:
    a, b = duel.players
    with accounts.connect() as conn:
        match_id = conn.execute(
            """
            INSERT INTO matches (player_a_id, player_b_id, winner_id, status,
                                 elo_delta_a, elo_delta_b, created_at, finished_at)
            VALUES (%s, %s, %s, 'finished', %s, %s, %s, %s)
            RETURNING id
            """,
            (
                a, b, duel.winner,
                duel.elo_after[a] - duel.elo_before[a],
                duel.elo_after[b] - duel.elo_before[b],
                datetime.fromtimestamp(duel.created_at, timezone.utc),
                datetime.fromtimestamp(duel.ended_at, timezone.utc),
            ),
        ).fetchone()[0]
        for r in duel.rounds:
            if r.resolved_at is None:  # the round a forfeit cut short
                continue
            ba, bb = r.barks[a], r.barks[b]
            conn.execute(
                """
                INSERT INTO rounds (match_id, round_index, score_a, loudness_a, likeness_a,
                                    score_b, loudness_b, likeness_b)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (match_id, r.index, ba.score, ba.loudness, ba.likeness, bb.score, bb.loudness, bb.likeness),
            )
        for pid in (a, b):
            won = int(duel.winner == pid)
            lost = int(duel.winner is not None and duel.winner != pid)
            row = conn.execute(
                """
                UPDATE users SET elo = %s, wins = wins + %s, losses = losses + %s
                WHERE id = %s
                RETURNING id, display_name, elo, wins, losses
                """,
                (arena.players[pid].elo, won, lost, pid),
            ).fetchone()
            leaderboard.upsert_user(conn, *row)
        conn.commit()


def recent(user_id: str, limit: int = 20) -> list[dict]:
    with accounts.connect() as conn:
        rows = conn.execute(
            """
            SELECT m.id, m.finished_at, m.winner_id,
                   CASE WHEN m.player_a_id = %(me)s THEN m.elo_delta_a ELSE m.elo_delta_b END,
                   them.display_name,
                   (SELECT count(*) FROM rounds r WHERE r.match_id = m.id)
            FROM matches m
            JOIN users them
              ON them.id = CASE WHEN m.player_a_id = %(me)s THEN m.player_b_id ELSE m.player_a_id END
            WHERE %(me)s IN (m.player_a_id, m.player_b_id) AND m.status = 'finished'
            ORDER BY m.finished_at DESC
            LIMIT %(limit)s
            """,
            {"me": user_id, "limit": limit},
        ).fetchall()
    return [
        {
            "id": str(match_id),
            "finishedAt": finished_at.isoformat(),
            "result": "draw" if winner is None else "win" if str(winner) == user_id else "loss",
            "eloChange": delta,
            "opponent": opponent,
            "rounds": rounds,
        }
        for match_id, finished_at, winner, delta, opponent, rounds in rows
    ]


def handle(handler: BaseHTTPRequestHandler) -> None:
    try:
        user = accounts.require_user(accounts.session_token(handler))
        query = parse_qs(urlparse(handler.path).query)
        try:
            limit = min(max(int((query.get("limit") or ["20"])[0]), 1), 50)
        except ValueError as err:
            raise accounts.AccountError(400, "limit must be an integer.") from err
        handler._send_json(200, {"matches": recent(user["id"], limit)})
    except accounts.AccountError as err:
        handler._send_json(err.status, {"error": err.message})
    except Exception as err:
        handler._send_json(500, {"error": str(err)})
