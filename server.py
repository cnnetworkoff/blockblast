"""Shared Classic rankings, served by WSGI with a durable SQLite volume."""

from contextlib import closing
from hashlib import sha256
from http import HTTPStatus
import json
import os
from pathlib import Path
import re
import sqlite3
import time


SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    player TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 2147483647),
    achieved_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS rank_entries ON entries (score DESC, achieved_at, player);
"""

UPDATE_ENTRY = """
INSERT INTO entries (player, name, score, achieved_at) VALUES (?, ?, ?, ?)
ON CONFLICT (player) DO UPDATE SET
    name = excluded.name,
    score = MAX(entries.score, excluded.score),
    achieved_at = CASE WHEN excluded.score > entries.score
                      THEN excluded.achieved_at ELSE entries.achieved_at END
"""

TOP_SCORES = """
SELECT name, score, player = ? FROM entries
ORDER BY score DESC, achieved_at, player LIMIT 50
"""

PERSONAL_RANK = """
SELECT entry.name, entry.score, 1 + (
    SELECT COUNT(*) FROM entries AS other
    WHERE other.score > entry.score
       OR (other.score = entry.score AND (other.achieved_at, other.player) < (entry.achieved_at, entry.player))
)
FROM entries AS entry WHERE entry.player = ?
"""

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{2,19}")
TOKEN = re.compile(r"Bearer ([a-f0-9]{64})")


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def response(start_response, status, payload):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    start_response(f"{status.value} {status.phrase}", [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
    ])
    return [body]


def player_key(environ, required=False):
    header = environ.get("HTTP_AUTHORIZATION")
    if header is None and not required:
        return ""
    match = TOKEN.fullmatch(header or "")
    if not match:
        raise RequestError(HTTPStatus.UNAUTHORIZED, "Player token required")
    return sha256(match[1].encode("ascii")).hexdigest()


def read_score(environ):
    try:
        length = int(environ.get("CONTENT_LENGTH") or "0")
        if not 0 < length <= 1024:
            raise ValueError
        payload = json.loads(environ["wsgi.input"].read(length))
        if not isinstance(payload, dict):
            raise ValueError
        name = payload.get("name")
        score = payload.get("score")
        if not isinstance(name, str) or not NAME.fullmatch(name) or name != name.strip():
            raise ValueError
        if type(score) is not int or not 0 < score <= 2_147_483_647:
            raise ValueError
    except (UnicodeDecodeError, ValueError) as error:
        raise RequestError(HTTPStatus.BAD_REQUEST, "Invalid display name or score") from error
    return name, score


def ranking(connection, player):
    leaders = [
        {"name": name, "score": score, "rank": rank, "isYou": bool(is_you)}
        for rank, (name, score, is_you) in enumerate(connection.execute(TOP_SCORES, (player,)), start=1)
    ]
    personal = next((row for row in leaders if row["isYou"]), None)
    if player and personal is None:
        entry = connection.execute(PERSONAL_RANK, (player,)).fetchone()
        if entry:
            name, score, rank = entry
            personal = {"name": name, "score": score, "rank": rank, "isYou": True}
    return {"leaders": leaders, "personal": personal}


def create_app(database):
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database, timeout=5)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)

    def app(environ, start_response):
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]
        try:
            if path == "/healthz" and method == "GET":
                return response(start_response, HTTPStatus.OK, {"ok": True})
            if path == "/v1/leaderboard" and method == "GET":
                player = player_key(environ)
                with closing(sqlite3.connect(database, timeout=5)) as connection, connection:
                    connection.execute("BEGIN")
                    return response(start_response, HTTPStatus.OK, ranking(connection, player))
            if path == "/v1/leaderboard/me" and method in {"PUT", "DELETE"}:
                score = read_score(environ) if method == "PUT" else None
                player = player_key(environ, required=True)
                with closing(sqlite3.connect(database, timeout=5)) as connection, connection:
                    if score is None:
                        connection.execute("DELETE FROM entries WHERE player = ?", (player,))
                    else:
                        name, points = score
                        connection.execute(UPDATE_ENTRY, (player, name, points, time.time_ns()))
                return response(start_response, HTTPStatus.OK, {"ok": True})
            return response(start_response, HTTPStatus.NOT_FOUND, {"error": "Unknown route"})
        except RequestError as error:
            return response(start_response, error.status, {"error": str(error)})
        except sqlite3.OperationalError:
            return response(start_response, HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Try again"})

    return app


def app_factory():
    return create_app(os.environ.get("LEADERBOARD_DB", "data/leaderboard.sqlite3"))


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    with make_server("127.0.0.1", 8080, app_factory()) as server:
        server.serve_forever()
