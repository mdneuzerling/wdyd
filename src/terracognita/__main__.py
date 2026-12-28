"""The command line. `terracognita PATH` makes sure a server is running and opens the page."""

import argparse
import signal
import sys
import webbrowser
from pathlib import Path

from . import daemon, highlights, messages
from .server import Application, make_server

COMMANDS = """\
other commands:
  terracognita serve PATH  run the server in the foreground, for debugging
  terracognita status      list the running servers
  terracognita stop        stop all running servers

for coding agents:
  terracognita wait PATH           wait for messages from the page, then print them
  terracognita reply PATH ID FILE  answer a message with the text in a file
"""
NAMES = ("serve", "status", "stop", "wait", "reply")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # an agent reads this, whatever the system uses
    arguments = sys.argv[1:]
    command = arguments[0] if arguments and arguments[0] in NAMES else None
    if command:
        arguments = arguments[1:]

    parser = argparse.ArgumentParser(
        prog=f"terracognita {command}" if command else "terracognita",
        description="See a codebase, and changes to it, as a globe.",
        epilog=None if command else COMMANDS,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    if command not in ("status", "stop"):
        parser.add_argument("repository", type=Path, metavar="PATH")
    if command == "reply":
        parser.add_argument("id", type=int, metavar="ID")
        parser.add_argument("file", type=Path, metavar="FILE")
    if command in (None, "serve"):
        parser.add_argument("--from", dest="from_rev", metavar="REV",
                            help="compare from this revision (default: HEAD)")
        parser.add_argument("--to", dest="to_rev", metavar="REV",
                            help="compare to this revision (default: the working tree)")
        parser.add_argument("--port", type=int, default=0, help="default: any free port")
    if command is None:
        parser.add_argument("--highlights", type=Path, metavar="FILE",
                            help='what to mark as urgent: a JSON file, outside the repository, '
                                 'like {"src/file:name": "why to look at it"}')
        parser.add_argument("--plan", type=Path, metavar="FILE",
                            help='how to go about the change: a JSON file, outside the repository, '
                                 'like [{"text": "Start here.", "names": ["src/file:name"]}]')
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
    elif command == "wait":
        wait(repo)
    elif command == "reply":
        reply(repo, args.id, args.file)
    else:
        told = args.highlights or args.plan
        if told:
            try:
                count, steps = highlights.save(repo, args.from_rev, args.to_rev,
                                               args.highlights, args.plan)
            except highlights.HighlightError as error:
                sys.exit(str(error))
            if count is not None:
                print(f"Highlighted: {count}")
            if steps is not None:
                print(f"Steps in the plan: {steps}")
        open_page(repo, args.from_rev, args.to_rev, args.port, not args.no_open)
        # It was run by an agent. One with something to answer has been told what to do.
        if told and not messages.unanswered(messages.everything(repo)):
            print(messages.invite(repo))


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


def wait(repo):
    if not daemon.read(daemon.record_path(repo)):
        others = [record["repo"] for record in daemon.running()]
        sys.exit(f"Terra Cognita is not running for {repo}."
                 + (f" It is running for: {', '.join(others)}" if others else ""))
    try:
        print(messages.wait(repo))
    except KeyboardInterrupt:
        pass


def reply(repo, id, file):
    try:
        text = file.read_text("utf-8-sig").strip()
    except (OSError, ValueError) as error:
        sys.exit(f"Could not read {file}: {error}")
    if not text:
        sys.exit(f"{file} is empty, so nothing was sent.")
    left = messages.answer(repo, id, text)
    if left is None:
        sys.exit(f"There is no open message {id} for {repo}. It may have been withdrawn.")
    print(f"Answered message {id}.")
    print(f"Still to answer: {', '.join(map(str, left))}" if left else messages.again(repo))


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
