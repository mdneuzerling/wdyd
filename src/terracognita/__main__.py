"""The command line. `terracognita PATH` makes sure a server is running and opens the page."""

import argparse
import signal
import sys
import webbrowser
from pathlib import Path

from . import daemon, highlights
from .server import Application, make_server

COMMANDS = """\
other commands:
  terracognita serve PATH  run the server in the foreground, for debugging
  terracognita status      list the running servers
  terracognita stop        stop all running servers
"""


def main():
    arguments = sys.argv[1:]
    command = arguments[0] if arguments[:1] in (["serve"], ["status"], ["stop"]) else None
    if command:
        arguments = arguments[1:]

    parser = argparse.ArgumentParser(
        prog=f"terracognita {command}" if command else "terracognita",
        description="See a codebase, and changes to it, as a globe.",
        epilog=None if command else COMMANDS,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    if command in (None, "serve"):
        parser.add_argument("repository", type=Path, metavar="PATH")
        parser.add_argument("--from", dest="from_rev", metavar="REV",
                            help="compare from this revision (default: HEAD)")
        parser.add_argument("--to", dest="to_rev", metavar="REV",
                            help="compare to this revision (default: the working tree)")
        parser.add_argument("--port", type=int, default=0, help="default: any free port")
    if command is None:
        parser.add_argument("--highlights", type=Path, metavar="FILE",
                            help='what to mark as urgent: a JSON file, outside the repository, '
                                 'like {"src/file:name": "why to look at it"}')
        parser.add_argument("--no-open", action="store_true", help="do not open a browser")
    args = parser.parse_args(arguments)

    if command == "status":
        return status()
    if command == "stop":
        return stop()
    if not args.repository.is_dir():
        parser.error(f"{args.repository} is not a directory")
    repo = args.repository.resolve()
    if command == "serve":
        serve(repo, args.from_rev, args.to_rev, args.port)
    else:
        if args.highlights:
            try:
                count = highlights.save(repo, args.from_rev, args.to_rev, args.highlights)
            except highlights.HighlightError as error:
                sys.exit(str(error))
            print(f"Highlighted: {count}")
        open_page(repo, args.from_rev, args.to_rev, args.port, not args.no_open)


def url(record):
    return f"http://127.0.0.1:{record['port']}/"


def open_page(repo, from_rev, to_rev, port, browser):
    """Make sure a server is showing what was asked for, then open the page."""
    record = daemon.read(daemon.record_path(repo))
    if record and ((record["from"], record["to"]) != (from_rev, to_rev)
                   or port not in (0, record["port"])):
        if not daemon.stop(record):
            sys.exit(f"Could not stop the server with process ID {record['pid']}.")
        # Keeping the port means that tabs already open still work after a reload.
        record = (daemon.start(repo, from_rev, to_rev, port or record["port"])
                  or (None if port else daemon.start(repo, from_rev, to_rev, 0)))
    elif not record:
        record = daemon.start(repo, from_rev, to_rev, port)
    if not record:
        log = daemon.record_path(repo).with_suffix(".log")
        sys.exit(f"The server did not start. See {log}\n{log.read_text()}")
    print(f"Terra Cognita: {url(record)}")
    if browser:
        webbrowser.open(url(record))


def serve(repo, from_rev, to_rev, port):
    lock = daemon.claim(repo)
    if not lock:
        sys.exit(f"A server is already running for {repo}. Run `terracognita stop` first.")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with lock:
        application = Application(repo, from_rev, to_rev)
        try:
            server = make_server(application, port)
            record = {"from": from_rev, "to": to_rev, "port": server.server_address[1]}
            daemon.publish(repo, **record)
            daemon.on_stop(repo, server.shutdown)
            print(f"Terra Cognita: {url(record)}  (Ctrl-C to stop)", flush=True)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            application.close()


def status():
    records = daemon.running()
    if not records:
        print("No servers are running.")
    for record in records:
        print(f"{url(record)}  {record['repo']}  "
              f"(from {record['from'] or 'HEAD'} to {record['to'] or 'the working tree'}, "
              f"process {record['pid']})")


def stop():
    records = daemon.running()
    if not records:
        print("No servers are running.")
    for record in records:
        if not daemon.stop(record):
            sys.exit(f"Could not stop the server with process ID {record['pid']}.")
        print(f"Stopped the server for {record['repo']}")


if __name__ == "__main__":
    main()
