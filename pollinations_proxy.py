"""Throttling forward-proxy for Pollinations (anonymous tier).

Problem: Pollinations' anonymous tier allows only 1 reply every 45
seconds per IP, but the OpenMinion agent loop makes several LLM calls
per run in quick succession, so the 2nd+ call fails with HTTP 402.
The SDK does not space its calls out.

Fix: point the OpenMinion config at this local proxy instead of
Pollinations directly. The proxy forwards each request to
https://text.pollinations.ai/openai/v1, but enforces a minimum
50-second gap between forwarded requests (a little over the 45s
limit), sleeping before forwarding when needed. This RESPECTS the
free-tier limit — it never exceeds it, it just waits. No API key,
no account, no bypass.

Run: python3 pollinations_proxy.py  (listens on 127.0.0.1:8898)
Logs forwarded requests to pollinations-proxy.log in the cwd.
Stop with Ctrl-C (or kill the process).
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

UPSTREAM = "https://text.pollinations.ai/openai/v1"
MIN_GAP_SECONDS = 50.0

_lock = threading.Lock()
_last_forwarded_at = [0.0]


def _log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}\n"
    with open("pollinations-proxy.log", "a", encoding="utf-8") as f:
        f.write(line)
    print(line, end="", flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        # Enforce the gap: wait until 50s after the last forwarded request.
        with _lock:
            now = time.monotonic()
            wait = MIN_GAP_SECONDS - (now - _last_forwarded_at[0])
            if wait > 0:
                _log(f"throttling: sleeping {wait:.1f}s before forwarding")
                time.sleep(wait)
            _last_forwarded_at[0] = time.monotonic()
        try:
            with httpx.Client(timeout=120.0) as client:
                resp = client.post(
                    f"{UPSTREAM}/chat/completions",
                    content=raw,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": self.headers.get("Authorization", ""),
                    },
                )
            _log(f"forwarded -> upstream HTTP {resp.status_code} ({len(resp.content)} bytes)")
            body = resp.content
            status = resp.status_code
        except httpx.HTTPError as exc:
            _log(f"upstream error: {exc.__class__.__name__}: {exc}")
            body = json.dumps(
                {"error": {"message": f"proxy upstream error: {exc}", "type": "proxy_error"}}
            ).encode()
            status = 502
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8898), Handler)
    _log("pollinations proxy listening on 127.0.0.1:8898")
    server.serve_forever()
