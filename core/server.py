"""The local page: `uv run python -m core serve`. One user, this computer only.

Searches run as background jobs because they take minutes. Jobs live in memory, so closing the
server forgets every person found.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from core.ask import ClaudeError
from core.finder import Progress, profile, search

log = logging.getLogger("people_finder.server")

HOST = "127.0.0.1"
PORT = 8765
PAGE = Path(__file__).with_name("page.html")
MAX_BODY = 200_000
MAX_DESCRIPTION = 2000
MAX_JOBS = 40
WORKERS = 4
POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class Jobs:
    def __init__(self) -> None:
        self._jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=WORKERS)

    def start(self, work: Callable[[Progress], dict[str, Any]]) -> str:
        job_id = uuid.uuid4().hex
        job: dict[str, Any] = {"state": "running", "step": "Starting"}
        with self._lock:
            self._jobs[job_id] = job
            while len(self._jobs) > MAX_JOBS:
                self._jobs.popitem(last=False)

        def update(**fields: Any) -> None:
            with self._lock:
                job.update(fields)

        def run() -> None:
            try:
                result = work(lambda step: update(step=step))
            except ClaudeError as exc:
                update(state="failed", error=str(exc))
            except Exception:
                log.exception("job failed")
                update(state="failed", error="Something broke here. The terminal has the details.")
            else:
                update(state="done", result=result)

        self._pool.submit(run)
        return job_id

    def close(self) -> None:
        """Drop searches that have not started, and wait for the running ones."""
        self._pool.shutdown(cancel_futures=True)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None


def _strings(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _search_work(body: dict[str, Any]) -> Callable[[Progress], dict[str, Any]] | None:
    description, like = body.get("description"), body.get("like")
    if not isinstance(description, str) or not 0 < len(description.strip()) <= MAX_DESCRIPTION:
        return None
    exclude = _strings(body.get("exclude"))
    resembling = like if isinstance(like, str) and like.strip() else None
    return lambda progress: search(
        description.strip(), exclude=exclude, like=resembling, progress=progress
    )


def _profile_work(body: dict[str, Any]) -> Callable[[Progress], dict[str, Any]] | None:
    person = body.get("person")
    if not isinstance(person, dict) or not isinstance(person.get("name"), str):
        return None
    return lambda progress: profile(person, progress)


WORK = {"/api/search": _search_work, "/api/profile": _profile_work}


class Handler(BaseHTTPRequestHandler):
    jobs: Jobs
    allowed: frozenset[str]

    def log_message(self, format: str, *args: Any) -> None:
        log.debug(format, *args)

    def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: dict[str, Any]) -> None:
        self._send(status, json.dumps(value).encode("ascii"))

    def _from_this_computer(self) -> bool:
        """Any website can send requests to localhost, so only this page's own are answered."""
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in self.allowed and (
            origin is None or origin.removeprefix("http://") in self.allowed
        )

    def do_GET(self) -> None:
        if not self._from_this_computer():
            return self._json(403, {"error": "This page only answers this computer."})
        if self.path == "/":
            return self._send(200, PAGE.read_bytes(), "text/html")
        job = self.jobs.get(self.path.removeprefix("/api/jobs/"))
        if job is None:
            return self._json(404, {"error": "Not found."})
        return self._json(200, job)

    def do_POST(self) -> None:
        if not self._from_this_computer():
            return self._json(403, {"error": "This page only answers this computer."})
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "Send JSON."})
        make = WORK.get(self.path)
        if make is None:
            return self._json(404, {"error": "Not found."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if 0 < length <= MAX_BODY else None
        except (ValueError, RecursionError):  # not a number, not JSON, or nested too deep
            body = None
        work = make(body) if isinstance(body, dict) else None
        if work is None:
            return self._json(400, {"error": "Describe who you are looking for."})
        return self._json(202, {"job": self.jobs.start(work)})


def make_server(port: int = PORT) -> ThreadingHTTPServer:
    class Bound(Handler):
        jobs = Jobs()

    class Server(ThreadingHTTPServer):
        def server_close(self) -> None:
            super().server_close()
            Bound.jobs.close()

    httpd = Server((HOST, port), Bound)
    bound = httpd.server_address[1]
    Bound.allowed = frozenset({f"{HOST}:{bound}", f"localhost:{bound}"})
    return httpd


def serve(port: int = PORT) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    httpd = make_server(port)
    log.info("open http://localhost:%s (Ctrl+C stops it)", httpd.server_address[1])
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("stopped")
    finally:
        httpd.server_close()
