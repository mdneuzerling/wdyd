"""The local web server. It listens on 127.0.0.1 only."""

import json
import threading
import time
import traceback
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import messages, review
from .plugin import Plugins
from .world import World

WEB = Path(__file__).with_name("web")
# Everything must come from this server, which is what keeps the page working offline.
POLICY = ("default-src 'self'; worker-src 'self' blob:; img-src 'self' data: blob:; "
          "style-src 'self' 'unsafe-inline'")
MAX_BODY = 1_000_000  # bytes


class Application:
    def __init__(self, repo, from_rev=None, to_rev=None):
        self.repo = Path(repo).resolve()
        self.arguments = self.repo, from_rev, to_rev
        self.plugin = Plugins()
        # Starting from the time, so that no page can mistake a new server's world for its own.
        self.world, self.count = None, int(time.time() * 1000)
        self.lock = threading.Lock()  # one set of plugins, one analysis at a time

    def analyse(self):
        """Look at the repository afresh."""
        repo, from_rev, to_rev = self.arguments
        self.count += 1
        world = World(self.count, repo, self.plugin, from_rev, to_rev)
        if self.world:
            self.world.close()
        self.world = world
        review.clear(repo, world)
        return world.payload()

    def current(self, world_id):
        """The world a page is showing, or None if it has since been replaced."""
        return self.world if self.world and self.world.id == world_id else None

    def close(self):
        if self.world:
            self.world.close()
        self.plugin.close()


class OutOfDate(Exception):
    """The page is showing a world that has been replaced."""


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {".html": "text/html; charset=utf-8", ".mjs": "text/javascript",
                      ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
                      ".svg": "image/svg+xml"}

    def __init__(self, *args, application, **kwargs):
        self.application = application
        super().__init__(*args, directory=str(WEB), **kwargs)

    def host_is_ours(self):
        """Refusing other host names stops a web page elsewhere reaching this server by
        pointing a domain at 127.0.0.1.
        """
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_POST(self):
        # What is sent here reaches an agent that can run commands, so take it only from
        # our own page. A browser always says which page a POST is from.
        if not self.host_is_ours() or self.headers.get("Origin") != f"http://{self.headers['Host']}":
            return self.send_error(HTTPStatus.FORBIDDEN, "Not sent by this page")
        if self.headers.get("Content-Type") != "application/json":
            return self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= MAX_BODY:
                raise ValueError("The message is empty or too long.")
            sent = json.loads(self.rfile.read(size))
            action = getattr(self, f"post_{self.path.removeprefix('/api/')}", None)
            if not action:
                return self.send_error(HTTPStatus.NOT_FOUND)
            action(self.application.repo, sent)
        except OutOfDate:
            return self.send_out_of_date()
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            return self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        self.send_json({})

    def post_ask(self, repo, sent):
        messages.ask(repo, [str(label) for label in sent["compared"]], *written(sent))

    def post_withdraw(self, repo, sent):
        review.withdraw(repo, int(sent["id"]))

    def post_accept(self, repo, sent):
        review.accept(repo, self.world_of(sent), sent["ids"])

    def post_undo(self, repo, sent):
        review.undo(repo, sent["ids"])

    def post_request(self, repo, sent):
        review.request(repo, self.world_of(sent), *written(sent))

    def post_remove(self, repo, sent):
        review.remove(repo, sent["id"])

    def post_submit(self, repo, sent):
        review.submit(repo, self.world_of(sent))

    def world_of(self, sent):
        """The world the reader was looking at, so that they decide on the code they saw."""
        world = self.application.current(sent["world"])
        if not world:
            raise OutOfDate
        return world

    def do_GET(self):
        if not self.host_is_ours():
            return self.send_error(HTTPStatus.FORBIDDEN, "Unexpected Host header")
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.path == "/api/messages":  # without the lock, so it answers during an analysis
            repo = self.application.repo
            world = self.application.current(int(query.get("world", 0)))
            return self.send_json({
                "listening": messages.listening(repo), "wait": messages.command(repo),
                "messages": [m for m in messages.everything(repo) if not m["withdrawn"]],
                "review": world and review.show(repo, world)})  # null if out of date
        try:
            with self.application.lock:
                if url.path == "/api/world":
                    return self.send_json(self.application.analyse())
                if url.path in ("/api/references", "/api/source"):
                    world = self.application.current(int(query["world"]))
                    if world is None:
                        return self.send_out_of_date()
                    if url.path == "/api/references":
                        return self.send_json(world.references())
                    # Only IDs and files that this analysis listed are accepted. A path is
                    # looked up in that list and never read from disk here.
                    reply = (world.file(query["file"]) if "file" in query
                             else world.source(query.get("id")))
                    if reply:
                        return self.send_json(reply)
                    return self.send_json({"error": "There is no such definition or file."},
                                          HTTPStatus.NOT_FOUND)
            self.send_error(HTTPStatus.NOT_FOUND)
        except Exception as error:
            traceback.print_exc()
            self.send_json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def send_out_of_date(self):
        self.send_json({"error": "The page is out of date. Reload it."}, HTTPStatus.CONFLICT)

    def send_json(self, data, status=HTTPStatus.OK):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(HTTPStatus.NOT_FOUND)

    def log_message(self, format, *args):
        pass


def written(sent):
    """What the reader wrote, and the code it is about."""
    about, where, quote, text = (sent[key].strip("\n")
                                 for key in ("about", "where", "quote", "text"))
    if not about or not text.strip():
        raise ValueError("The message is empty.")
    return about, where, quote, text


def make_server(application, port=0):
    def handler(*args, **kwargs):
        return Handler(*args, application=application, **kwargs)

    return ThreadingHTTPServer(("127.0.0.1", port), handler)
