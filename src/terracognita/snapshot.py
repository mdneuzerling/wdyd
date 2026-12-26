"""Two views of a repository: directories to analyse, with the list of files in each.

Nothing here writes to the repository. A revision is read with `ls-tree` and `cat-file`,
which run no filters or hooks and leave the index alone.
"""

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Snapshot:
    label: str
    root: Path
    files: list = field(default_factory=list)
    others: dict = field(default_factory=dict)  # symlinks and submodules: path -> identity

    def read(self, path):
        """The contents, with Unix line endings in text.

        Git may check files out with Windows line endings, which is not a change.
        """
        data = (self.root / path).read_bytes()
        return data if b"\0" in data else data.replace(b"\r\n", b"\n")


def git(repo, *args, stdin=None):
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    command = ["git", "-C", str(repo), "-c", "core.fsmonitor=false", "-c", "core.quotePath=false"]
    return subprocess.run(command + list(args), input=stdin, env=env, check=True,
                          capture_output=True).stdout


def is_git(repo):
    try:
        return git(repo, "rev-parse", "--is-inside-work-tree").strip() == b"true"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def has_commits(repo):
    try:
        git(repo, "rev-parse", "--verify", "--quiet", "HEAD")
        return True
    except subprocess.CalledProcessError:
        return False


def take(repo, from_rev, to_rev, scratch, ignore_dirs):
    """Return (old, new). `to_rev` of None means the working tree."""
    repo, scratch = Path(repo).resolve(), Path(scratch)
    if not is_git(repo):
        if from_rev or to_rev:
            raise ValueError(f"{repo} is not a Git repository, so it has no revisions")
        return Snapshot("nothing (no Git)", scratch), walk(repo, ignore_dirs)
    new = revision(repo, to_rev, scratch / "new") if to_rev else working_tree(repo)
    if not from_rev and not has_commits(repo):
        return Snapshot("nothing (no commits)", scratch), new
    return revision(repo, from_rev or "HEAD", scratch / "old"), new


def working_tree(repo):
    """Tracked and untracked files, without ignored ones."""
    snapshot = Snapshot("working tree", repo)
    listing = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in sorted(set(os.fsdecode(listing).split("\0")) - {""}):
        add_from_disk(snapshot, name.rstrip("/"))
    return snapshot


def walk(repo, ignore_dirs):
    """Every file, for a directory without Git."""
    snapshot = Snapshot("files on disk", repo)
    for folder, dirs, names in os.walk(repo):
        links = [d for d in dirs if (Path(folder) / d).is_symlink()]
        dirs[:] = sorted(d for d in dirs
                         if d not in links and d not in ignore_dirs and not d.startswith("."))
        for name in sorted(names + links):
            add_from_disk(snapshot, (Path(folder) / name).relative_to(repo).as_posix())
    return snapshot


def add_from_disk(snapshot, name):
    path = snapshot.root / name
    if path.is_symlink():  # never followed: it could point outside the repository
        snapshot.others[name] = f"link to {os.readlink(path)}"
    elif path.is_file():
        snapshot.files.append(name)
    elif path.is_dir():
        snapshot.others[name] = "nested repository"


def revision(repo, rev, target):
    """Write the files of a revision into `target`."""
    try:
        commit = git(repo, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}")
    except subprocess.CalledProcessError:
        raise ValueError(f"unknown revision: {rev}") from None
    commit = commit.decode().strip()
    snapshot = Snapshot(f"{rev} ({commit[:8]})", target)
    target.mkdir(parents=True)
    blobs = []
    for entry in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0")[:-1]:
        details, name = entry.split(b"\t", 1)
        mode, kind, object_id = details.decode().split()
        name = os.fsdecode(name)
        if kind != "blob" or mode == "120000":
            snapshot.others[name] = f"object {object_id}"
        else:
            blobs.append((name, object_id))
    output = git(repo, "cat-file", "--batch", stdin="".join(f"{o}\n" for _, o in blobs).encode())
    position = 0
    for name, _ in blobs:
        header_end = output.index(b"\n", position)
        size = int(output[position:header_end].split()[2])
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(output[header_end + 1:header_end + 1 + size])
        position = header_end + size + 2
        snapshot.files.append(name)
    return snapshot
