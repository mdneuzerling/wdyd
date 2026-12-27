"""Small JSON files, beside the server's record, that several processes may change."""

import json
import os
from contextlib import contextmanager

from filelock import FileLock

from . import daemon


def path(repo, name):
    return daemon.record_path(repo).with_suffix(f".{name}")


@contextmanager
def opened(repo, name, empty):
    """What is kept under this name, which no one else can touch meanwhile. Changes are saved."""
    daemon.STATE.mkdir(parents=True, exist_ok=True)
    file = path(repo, name)
    with FileLock(path(repo, f"{name}-lock")):
        before = file.read_text() if file.exists() else json.dumps(empty)
        kept = json.loads(before)
        yield kept
        after = json.dumps(kept)
        if after != before:
            fresh = path(repo, f"{name}-new")
            fresh.write_text(after)
            os.replace(fresh, file)  # so that a crash cannot leave half a file
