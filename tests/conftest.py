import subprocess

import pytest

from terracognita import diff, snapshot
from terracognita.plugin import Plugins


@pytest.fixture(scope="session")
def plugin():
    with Plugins() as plugin:
        yield plugin


class Repo:
    """A throwaway repository to make changes in."""

    def __init__(self, path, plugin, scratch):
        self.path, self.plugin, self.scratch, self.runs = path, plugin, scratch, 0

    def write(self, files):
        for name, text in files.items():
            target = self.path / name
            if text is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)

    def git(self, *args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "-C", str(self.path), *identity, *args], check=True,
                       capture_output=True)

    def commit(self, files):
        if not (self.path / ".git").exists():
            self.git("init", "-q")
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def compare(self, from_rev=None, to_rev=None):
        self.runs += 1
        ignore = self.plugin.request("describe")["ignore_dirs"]
        old, new = snapshot.take(self.path, from_rev, to_rev,
                                 self.scratch / str(self.runs), ignore)
        graphs = [self.plugin.request("structure", root=str(s.root), files=s.files)
                  for s in (old, new)]
        return diff.compare(*graphs, old, new)


@pytest.fixture
def repo(tmp_path, plugin):
    (tmp_path / "repo").mkdir()
    return Repo(tmp_path / "repo", plugin, tmp_path / "scratch")
