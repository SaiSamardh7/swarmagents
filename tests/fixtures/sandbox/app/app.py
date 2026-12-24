"""Tiny app for the sandbox tests. MODE plants one defect; without it the app is healthy.

POST /items stores a line, GET /items lists them, GET / answers a page.
"""
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = os.environ.get("MODE", "")
SAVED, MEMORY, BUSY = "items.txt", [], threading.Semaphore(3)


def items():
    if MODE == "forgets":
        return MEMORY
    return open(SAVED).read().split() if os.path.exists(SAVED) else []


class Handler(BaseHTTPRequestHandler):
    def answer(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain" if MODE == "api" else "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.path == "/crash-for-tests":  # lets a journey test what happens when the app dies
            threading.Timer(0.2, os._exit, [1]).start()
            return self.answer(200, "bye")
        if MODE == "error":
            return self.answer(500, "boom")
        if MODE == "overload":
            if not BUSY.acquire(blocking=False):
                return self.answer(503, "too busy")
            time.sleep(0.05)
            BUSY.release()
        if self.path not in ("/", "/items"):
            return self.answer(404, "not here")
        self.answer(200, " ".join(items()) if self.path == "/items" else "<h1>Items</h1>")

    def do_POST(self):
        item = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if MODE == "forgets":
            MEMORY.append(item)
        else:
            with open(SAVED, "a") as fh:
                fh.write(item + "\n")
        self.answer(201, "saved")

    def log_message(self, *args):
        pass


if MODE == "crash":
    sys.exit("missing setting")
if MODE == "silent":
    time.sleep(60)
if MODE == "daemon" and "child" not in sys.argv:  # escapes the process group, and stops by itself
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "child"], start_new_session=True)
    time.sleep(60)
server = ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler)
if MODE == "daemon":
    threading.Timer(6, server.shutdown).start()
server.serve_forever()
