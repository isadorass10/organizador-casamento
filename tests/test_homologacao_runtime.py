from contextlib import contextmanager
from threading import Thread
import unittest
from unittest.mock import patch

from operacao import homologacao_runtime as runtime
from operacao import homologacao_wsgi as origin


@contextmanager
def readiness_listener():
    with runtime.ReadinessServer(("::", 0), runtime.Readiness) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


class HomologacaoRuntimeTest(unittest.TestCase):
    def test_rejects_missing_or_mismatched_database_ca(self):
        for pem in (None, "invalid", "-----BEGIN CERTIFICATE-----\nYQ==\n-----END CERTIFICATE-----"):
            with self.assertRaisesRegex(ValueError, "CA de homologação"):
                runtime.database_ca(pem)

    def test_health_only_reports_readiness(self):
        with readiness_listener() as port:
            with patch.object(runtime, "ready", return_value=True):
                self.assertTrue(runtime.http_ok(port, "/_railway/ready"))
                self.assertFalse(runtime.http_ok(port, "/"))
            with patch.object(runtime, "ready", return_value=False):
                self.assertFalse(runtime.http_ok(port, "/_railway/ready"))

    def test_readiness_requires_both_processes(self):
        for origin_ready, tunnel_ready in [(False, False), (False, True), (True, False), (True, True)]:
            with patch.object(runtime, "http_ok", side_effect=[origin_ready, tunnel_ready]):
                self.assertEqual(runtime.ready(), origin_ready and tunnel_ready)

    def request_origin(self, **overrides):
        environ = {
            "HTTP_HOST": runtime.HOST, "REMOTE_ADDR": "127.0.0.1",
            "HTTP_CF_CONNECTING_IP": "192.0.2.20", "PATH_INFO": "/",
            "HTTP_X_FORWARDED_FOR": "192.0.2.40", "HTTP_X_FORWARDED_PROTO": "http",
            "HTTP_FORWARDED": "proto=http",
        }
        environ.update(overrides)
        response = {}

        def app(env, start_response):
            response["env"] = env.copy()
            start_response("200 OK", [("cache-control", "public")])
            return [b"app"]

        def start_response(status, headers, exc_info=None):
            response.update(status=status, headers=dict(headers))

        response["body"] = b"".join(origin.behind_tunnel(app)(environ, start_response))
        return response

    def test_forwarding_and_cache(self):
        response = self.request_origin()
        self.assertEqual(response["env"]["REMOTE_ADDR"], "192.0.2.20")
        self.assertEqual(response["env"]["wsgi.url_scheme"], "https")
        self.assertFalse(any(key.startswith("HTTP_X_FORWARDED_") for key in response["env"]))
        self.assertNotIn("HTTP_FORWARDED", response["env"])
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(response["headers"]["X-Robots-Tag"], "noindex, nofollow")

    def test_rejects_wrong_host_peer_and_client_address(self):
        for case in ({"HTTP_HOST": "localhost"}, {"REMOTE_ADDR": "192.0.2.1"},
                     {"HTTP_CF_CONNECTING_IP": "invalid"}):
            self.assertEqual(self.request_origin(**case)["status"], "403 Forbidden")

    def test_robots_and_sitemap(self):
        self.assertIn(b"Disallow: /", self.request_origin(PATH_INFO="/robots.txt")["body"])
        self.assertEqual(self.request_origin(PATH_INFO="/sitemap.xml")["status"], "404 Not Found")


if __name__ == "__main__":
    unittest.main()
