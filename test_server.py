from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from wsgiref.simple_server import WSGIRequestHandler, make_server

from server import create_app


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class LeaderboardTests(TestCase):
    def setUp(self):
        storage = self.enterContext(TemporaryDirectory())
        self.database = Path(storage) / "rankings.sqlite3"
        self.server = make_server("127.0.0.1", 0, create_app(self.database), handler_class=QuietHandler)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def call(self, method="GET", path="/v1/leaderboard", token=None, payload=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if payload is not None:
            headers["Content-Type"] = "application/json"
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, path, json.dumps(payload) if payload is not None else None, headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def submit(self, token, name, score):
        return self.call("PUT", "/v1/leaderboard/me", token, {"name": name, "score": score})

    def test_two_installations_share_rankings_and_only_see_their_own_personal_rank(self):
        self.assertEqual(self.submit("a" * 64, "Cherry", 120)[0], 200)
        self.assertEqual(self.submit("b" * 64, "Glaze", 200)[0], 200)
        self.assertEqual(self.submit("a" * 64, "Cherry", 60)[0], 200)
        _, public = self.call()
        self.assertEqual([row["score"] for row in public["leaders"]], [200, 120])
        self.assertIsNone(public["personal"])
        _, private = self.call(token="a" * 64)
        self.assertEqual(private["personal"], {"name": "Cherry", "score": 120, "rank": 2, "isYou": True})
        self.assertEqual(self.call("DELETE", "/v1/leaderboard/me", "b" * 64)[0], 200)
        self.assertEqual(self.call(token="a" * 64)[1]["personal"]["rank"], 1)

    def test_authentication_and_input_validation(self):
        self.assertEqual(self.submit(None, "Valid name", 100)[0], 401)
        self.assertEqual(self.submit("not a token", "Valid name", 100)[0], 401)
        self.assertEqual(self.submit("a" * 64, "Invalid/name", 100)[0], 400)
        self.assertEqual(self.submit("a" * 64, "Valid name", True)[0], 400)
        self.assertEqual(self.submit("a" * 64, "Valid name", -1)[0], 400)
        self.assertEqual(self.call()[1]["leaders"], [])

    def test_best_is_idempotent_and_survives_service_restart(self):
        token = "c" * 64
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda score: self.submit(token, "Crimson", score), [95, 45, 120, 15]))
        self.server.set_app(create_app(self.database))
        self.assertEqual(self.call(token=token)[1]["personal"]["score"], 120)

    def test_personal_rank_is_returned_outside_the_top_fifty(self):
        for index in range(51):
            self.assertEqual(self.submit(f"{index:064x}", f"Player {index}", 100 - index)[0], 200)
        _, rankings = self.call(token=f"{50:064x}")
        self.assertEqual(len(rankings["leaders"]), 50)
        self.assertEqual(rankings["personal"]["rank"], 51)
