import concurrent.futures
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

from quarry.store import Store
from run import Handler
from test_quarry import request


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.store = Store(self.temp.name, "fixture")
        self.server.manager = SimpleNamespace(wake=threading.Event())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def call(self, body, workspace=True, raw=False, origin=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=5
        )
        headers = {"Content-Type": "application/json"}
        if workspace:
            headers["X-Quarry-Workspace"] = self.server.store.workspace_id
        if origin:
            headers["Origin"] = origin
        connection.request(
            "POST", "/api/experiments", body if raw else json.dumps(body), headers
        )
        response = connection.getresponse()
        value = (response.status, json.loads(response.read()))
        connection.close()
        return value

    def test_concurrent_actual_http_retry_and_conflict(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(lambda _: self.call(request()), range(6)))
        self.assertEqual(sorted(code for code, _ in responses), [200] * 5 + [202])
        self.assertEqual(len({value["id"] for _, value in responses}), 1)
        self.assertEqual(self.call({**request(), "runs": 7})[0], 409)

    def test_wire_failures_and_workspace_origin_fences(self):
        for body in (
            {**request(), "kind": []},
            {**request(), "indexes": [{}]},
            {**request(), "parameters": {"x": True}},
        ):
            self.assertEqual(self.call(body)[0], 400)
        for body in ('{"kind":"read","kind":"write"}', '{"runs":NaN}', "[1,2]"):
            self.assertEqual(self.call(body, raw=True)[0], 400)
        self.assertEqual(self.call(request(), workspace=False)[0], 409)
        self.assertEqual(
            self.call(request(), origin="https://elsewhere.invalid")[0], 403
        )
        self.assertEqual(len(self.server.store.list()), 0)
