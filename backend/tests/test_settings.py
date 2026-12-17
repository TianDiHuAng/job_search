"""LLM settings contract tests: encrypted key storage, masking, connectivity check."""

import asyncio
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.llm.client import check_connectivity


def test_llm_config_masks_key(client, auth_headers):
    put = client.put(
        "/api/settings/llm",
        json={
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-chat",
            "api_key": "sk-abcdefgh",
        },
        headers=auth_headers,
    )
    assert put.status_code == 200
    put_body = put.json()
    assert put_body["has_key"] is True
    assert "abcdefgh" not in put_body["api_key_masked"]

    r = client.get("/api/settings/llm", headers=auth_headers).json()
    assert r["has_key"] is True
    assert "abcdefgh" not in r["api_key_masked"]
    assert r["base_url"] == "https://api.deepseek.com"
    assert r["model"] == "deepseek-chat"


def test_llm_check_unreachable_is_fast_failure(client, auth_headers):
    started = time.monotonic()
    r = client.post(
        "/api/settings/llm/check",
        json={"base_url": "http://127.0.0.1:9/v1", "api_key": "x", "model": "m"},
        headers=auth_headers,
    )
    elapsed = time.monotonic() - started
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert elapsed < 10.0


class _QuietHTTPServer(ThreadingHTTPServer):
    """A local test server that never prints handler tracebacks."""

    daemon_threads = True

    def handle_error(self, request, client_address):  # noqa: D102 - intentionally silent
        pass


class _ProbeHandler(BaseHTTPRequestHandler):
    """Responds to ``/models`` with ``models_status`` and 200s chat completions."""

    models_status = 200

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass

    def _send_json(self, status: int, payload: str) -> None:
        body = payload.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):  # noqa: N802 - stdlib signature
        if self.path.split("?")[0].endswith("/models") and self.models_status == 200:
            self._send_json(200, '{"data": [{"id": "test-model"}]}')
        else:
            self._send_json(404, "{}")

    def do_POST(self):  # noqa: N802 - stdlib signature
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        self._send_json(200, '{"choices": []}')


def _start_probe_server(models_status: int) -> tuple[_QuietHTTPServer, threading.Thread, int]:
    handler = type("_Handler", (_ProbeHandler,), {"models_status": models_status})
    server = _QuietHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return server, thread, server.server_address[1]


def _stop_probe_server(server: _QuietHTTPServer, thread: threading.Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2.0)


def test_llm_check_succeeds_against_models_endpoint():
    """The happy path returns ok=True when GET /models answers 2xx."""
    server, thread, port = _start_probe_server(models_status=200)
    try:
        ok, message = asyncio.run(
            check_connectivity(f"http://127.0.0.1:{port}/v1", "k", "m", timeout=3.0)
        )
    finally:
        _stop_probe_server(server, thread)
    assert ok is True
    assert message


def test_llm_check_falls_back_to_chat_when_models_missing():
    """A 404 on /models falls back to one chat completion, which returns ok=True."""
    server, thread, port = _start_probe_server(models_status=404)
    try:
        ok, message = asyncio.run(
            check_connectivity(f"http://127.0.0.1:{port}/v1", "k", "m", timeout=3.0)
        )
    finally:
        _stop_probe_server(server, thread)
    assert ok is True
    assert message


def test_llm_check_hanging_endpoint_is_capped():
    """An endpoint that accepts but never replies is cut off by the timeout cap."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    accepted: list[socket.socket] = []

    def _accept_and_hang() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        accepted.append(conn)
        try:
            conn.recv(4096)  # consume the request, then never respond
            time.sleep(5)
        except OSError:
            pass

    server_thread = threading.Thread(target=_accept_and_hang, daemon=True)
    server_thread.start()

    outcome: dict[str, tuple[bool, str]] = {}

    def _run_probe() -> None:
        outcome["value"] = asyncio.run(
            check_connectivity(f"http://127.0.0.1:{port}/v1", "k", "m", timeout=0.5)
        )

    started = time.monotonic()
    probe_thread = threading.Thread(target=_run_probe, daemon=True)
    probe_thread.start()
    probe_thread.join(timeout=3.0)
    elapsed = time.monotonic() - started
    try:
        assert not probe_thread.is_alive(), "check_connectivity did not respect its timeout"
        assert elapsed < 3.0, f"probe took {elapsed:.2f}s, expected well under 3s"
        ok, message = outcome["value"]
        assert ok is False
        assert message == "连接超时"
    finally:
        for conn in accepted:
            conn.close()
        listener.close()
