"""The local web server. It listens on 127.0.0.1 only."""

import json
import threading
import traceback
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .plugin import Plugin
from .world import World

WEB = Path(__file__).with_name("web")
# Everything must come from this server, which is what keeps the page working offline.
POLICY = ("default-src 'self'; worker-src 'self' blob:; img-src 'self' data: blob:; "
          "style-src 'self' 'unsafe-inline'")


class Application:
    def __init__(self, repo, from_rev=None, to_rev=None):
        self.arguments = repo, from_rev, to_rev
        self.plugin = Plugin()
        self.world, self.count = None, 0
        self.lock = threading.Lock()  # one plugin, one analysis at a time

    def analyse(self):
        """Look at the repository afresh."""
        repo, from_rev, to_rev = self.arguments
        self.count += 1
        world = World(self.count, repo, self.plugin, from_rev, to_rev)
        if self.world:
            self.world.close()
        self.world = world
        return world.payload()

    def references(self, world_id, focus):
        if not self.world or self.world.id != world_id:
            return None
        return self.world.references(focus)

    def close(self):
        if self.world:
            self.world.close()
        self.plugin.close()


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {".html": "text/html; charset=utf-8", ".mjs": "text/javascript",
                      ".js": "text/javascript", ".css": "text/css", ".json": "application/json"}

    def __init__(self, *args, application, **kwargs):
        self.application = application
        super().__init__(*args, directory=str(WEB), **kwargs)

    def do_GET(self):
        # Refusing other host names stops a web page elsewhere reaching this server by
        # pointing a domain at 127.0.0.1.
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send_error(HTTPStatus.FORBIDDEN, "Unexpected Host header")
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        try:
            with self.application.lock:
                if url.path == "/api/world":
                    return self.send_json(self.application.analyse())
                if url.path == "/api/references":
                    reply = self.application.references(int(query["world"]), query.get("focus"))
                    if reply is None:
                        return self.send_json({"error": "The page is out of date. Reload it."},
                                              HTTPStatus.CONFLICT)
                    return self.send_json(reply)
            self.send_error(HTTPStatus.NOT_FOUND)
        except Exception as error:
            traceback.print_exc()
            self.send_json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)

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


def make_server(application, port=0):
    def handler(*args, **kwargs):
        return Handler(*args, application=application, **kwargs)

    return ThreadingHTTPServer(("127.0.0.1", port), handler)
