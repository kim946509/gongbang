import http.client
import importlib.util
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


LIVE = Path(__file__).resolve().parents[1] / "live"
sys.path.insert(0, str(LIVE))


class PrivateGatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        spec = importlib.util.spec_from_file_location("tested_gateway", LIVE / "server.py")
        cls.module = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, GONGBANG_OWNER="owner@example",
                        GONGBANG_ORIGIN="https://unit.test", GONGBANG_DATA=cls.temp.name):
            spec.loader.exec_module(cls.module)

    def test_private_socket_and_owner_check(self):
        path = Path(self.temp.name) / "run/gateway.sock"
        with self.module.private_gateway(path) as gateway:
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(BlockingIOError):
                with self.module.private_gateway(path):
                    self.fail("Second gateway unexpectedly acquired the live socket")
            worker = threading.Thread(target=gateway.serve_forever)
            worker.start()
            try:
                for headers, expected in [("", 403), ("Tailscale-User-Login: owner@example\r\n", 200),
                                          ("Tailscale-User-Login: owner@example\r\n" * 2, 403)]:
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(2)
                        client.connect(str(path))
                        client.sendall(("GET / HTTP/1.1\r\nHost: unit.test\r\nConnection: close\r\n"
                                        + headers + "\r\n").encode())
                        with http.client.HTTPResponse(client) as response:
                            response.begin()
                            self.assertEqual(response.status, expected)
                            response.read()
            finally:
                gateway.shutdown()
                worker.join()
        self.assertFalse(path.exists())

    def test_stale_socket_but_never_replace_file_or_link(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "gateway.sock"
            with socket.socket(socket.AF_UNIX) as stale:
                stale.bind(str(path))
            with self.module.private_gateway(path):
                self.assertTrue(path.is_socket())
            path.write_text("keep")
            with self.assertRaises(PermissionError):
                with self.module.private_gateway(path):
                    pass
            self.assertEqual(path.read_text(), "keep")
            link = root / "link"
            link.symlink_to(path)
            with self.assertRaises(PermissionError):
                with self.module.private_gateway(link):
                    pass
            root.chmod(0o755)
            with self.assertRaises(PermissionError):
                with self.module.private_gateway(root / "other.sock"):
                    pass

    @unittest.skipUnless(sys.platform == "darwin", "macOS network extension ingress")
    def test_loopback_forgery_rejected_before_http(self):
        with self.module.TailscaleExtensionServer(("127.0.0.1", 0), self.module.Handler) as gateway:
            worker = threading.Thread(target=gateway.handle_request)
            worker.start()
            try:
                with socket.create_connection(gateway.server_address, timeout=3) as client:
                    client.sendall(b"GET / HTTP/1.1\r\nHost: unit.test\r\nTailscale-User-Login: owner@example\r\n\r\n")
                    try:
                        self.assertEqual(client.recv(100), b"")
                    except ConnectionResetError:
                        pass
            finally:
                worker.join(4)
            self.assertFalse(worker.is_alive())
