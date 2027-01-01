#!/usr/bin/env python3
"""What answers on the stack's port when it refused to start: 503 to everything, with the reason.

    python3 server/refuse.py <port> <file with the reason>

So /health is never ready, and whoever started the pod can read why instead of waiting for a server that will not
come. The reason names model files and checksums, nothing else (server/model_lock.py). Standard library only.
"""
import http.server
import json
import sys


def handler(reason):
    body = json.dumps({"ok": False, "error": "refused to start", "reason": reason}).encode()

    class Refuse(http.server.BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self):
            self.send_response(503)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.send_header("connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        do_HEAD = do_POST = do_GET

        def log_message(self, *args):
            pass
    return Refuse


if __name__ == "__main__":
    with open(sys.argv[2], encoding="utf-8") as f:
        why = f.read().strip()
    http.server.ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1])), handler(why)).serve_forever()
