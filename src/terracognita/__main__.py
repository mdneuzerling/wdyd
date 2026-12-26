"""`terracognita PATH` starts the server and opens the page."""

import argparse
import signal
import sys
import webbrowser
from pathlib import Path

from .server import Application, make_server


def main():
    parser = argparse.ArgumentParser(
        prog="terracognita", description="See a codebase, and changes to it, as a globe.")
    parser.add_argument("repository", type=Path)
    parser.add_argument("--from", dest="from_rev", metavar="REV",
                        help="compare from this revision (default: HEAD)")
    parser.add_argument("--to", dest="to_rev", metavar="REV",
                        help="compare to this revision (default: the working tree)")
    parser.add_argument("--port", type=int, default=0, help="default: any free port")
    parser.add_argument("--no-open", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    if not args.repository.is_dir():
        parser.error(f"{args.repository} is not a directory")

    application = Application(args.repository, args.from_rev, args.to_rev)
    server = make_server(application, args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Terra Cognita: {url}  (Ctrl-C to stop)", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        application.close()


if __name__ == "__main__":
    main()
