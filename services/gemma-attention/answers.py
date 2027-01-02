"""Answers that wait in memory for whoever asked: a Unix socket, no file. The one who knows an answer's name connects,
writes the name and a newline, and reads the answer, which is then forgotten; or nothing, when none comes in WAIT_S.
"""
import os
import socketserver
import threading
import time

STALE_S = 60        # an answer nobody came for
WAIT_S = 2          # longer than any client waits


class Answers:
    def __init__(self, path):
        self.kept, self.change = {}, threading.Condition()
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        if os.path.exists(path):        # left by a vLLM that was killed
            os.unlink(path)
        answers = self

        class Handler(socketserver.StreamRequestHandler):
            timeout = WAIT_S

            def handle(self):
                try:
                    self.wfile.write(answers.take(self.rfile.readline(1000).decode().strip()))
                except (OSError, ValueError):       # a client that left, or no name
                    pass

        class Server(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True
            request_queue_size = 64

        self.server = Server(path, Handler)
        os.chmod(path, 0o600)
        threading.Thread(target=self.server.serve_forever, daemon=True, name="gemma-attention").start()

    def put(self, name, answer):
        now = time.monotonic()
        with self.change:
            self.kept = {n: (t, a) for n, (t, a) in self.kept.items() if now - t < STALE_S}
            self.kept[name] = now, answer
            self.change.notify_all()

    def take(self, name):
        with self.change:
            self.change.wait_for(lambda: name in self.kept, WAIT_S)
            return self.kept.pop(name, (0, b""))[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
