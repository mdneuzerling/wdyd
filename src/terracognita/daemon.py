"""Keeps track of the servers that are running, at most one for each repository.

A server holds a lock beside its record for as long as it lives. The operating system
drops the lock however the process ends, so a record left behind is never mistaken for a
running server. To stop a server, a file is left for it to find: unlike a signal, that
lets it tidy up on every operating system.
"""

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from filelock import FileLock, Timeout

STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "terracognita"
WAIT = 10  # seconds to allow a server to start or stop


def record_path(repo):
    return STATE / (hashlib.sha256(str(repo).encode()).hexdigest()[:16] + ".json")


def is_locked(path):
    """Whether a server has this record."""
    return is_held(path.with_suffix(".lock"))


def is_held(lock):
    """Whether a running process has this lock."""
    if not lock.exists():
        return False
    try:
        with FileLock(lock, timeout=0):
            return False
    except Timeout:
        return True


def read(path):
    """The record of a running server, or None."""
    if is_locked(path):
        try:
            return json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            pass  # still starting
    return None


def claim(repo):
    """Lock the record for this repository, or return None if a server already has it.

    The lock lasts until it is released, or the process ends.
    """
    STATE.mkdir(parents=True, exist_ok=True)
    path = record_path(repo)
    lock = FileLock(path.with_suffix(".lock"))
    try:
        lock.acquire(timeout=1)  # someone checking the lock holds it for a moment
    except Timeout:
        return None
    path.unlink(missing_ok=True)
    path.with_suffix(".stop").unlink(missing_ok=True)
    return lock


def publish(repo, **record):
    record_path(repo).write_text(json.dumps(record | {"repo": str(repo), "pid": os.getpid()}))


def on_stop(repo, callback):
    """Call `callback`, on another thread, once this server is asked to stop."""
    request = record_path(repo).with_suffix(".stop")

    def watch():
        while not request.exists():
            time.sleep(0.2)
        callback()

    threading.Thread(target=watch, daemon=True).start()


def running():
    """The records of all running servers."""
    records = filter(None, map(read, STATE.glob("*.json")))
    return sorted(records, key=lambda record: record["repo"])


def stop(record):
    """Stop a server and wait for it to go. Returns whether it did."""
    path = record_path(record["repo"])
    path.with_suffix(".stop").touch()
    deadline = time.monotonic() + WAIT
    while is_locked(path):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def start(repo, from_rev, to_rev, port):
    """Start a server in the background and return its record, or None if it failed."""
    STATE.mkdir(parents=True, exist_ok=True)
    path = record_path(repo)
    # -P and cwd keep files in the analysed repository from being imported.
    command = [sys.executable, "-P", "-m", "terracognita", "serve", str(repo),
               f"--port={port}"]
    command += [f"--from={from_rev}"] if from_rev else []
    command += [f"--to={to_rev}"] if to_rev else []
    # The server runs elsewhere, so relative Git settings have to be made absolute.
    environment = os.environ | {name: os.path.abspath(os.environ[name])
                                for name in ("GIT_DIR", "GIT_WORK_TREE") if name in os.environ}
    # Detached from this terminal, so that closing it or pressing Ctrl-C leaves the server.
    if os.name == "nt":
        detach = {"creationflags": subprocess.CREATE_NO_WINDOW
                  | subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        detach = {"start_new_session": True}
    with open(path.with_suffix(".log"), "w") as log:
        process = subprocess.Popen(
            command, cwd=STATE, env=environment, stdin=subprocess.DEVNULL, stdout=log,
            stderr=log, **detach)
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        record = read(path)
        if record:
            return record
        if process.poll() is not None:
            return None
        time.sleep(0.05)
    process.terminate()
    return None
