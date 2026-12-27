import hashlib
import subprocess

import pytest

from terracognita.plugin import Plugins
from terracognita.world import World

BASE = '''\
import os

LIMIT = 10
name = "a"


class Store:
    """Keeps things."""

    def save(self, item, retries=1):
        total = item + retries  # add them
        return total

    def load(self):
        return self.save(1)
'''
FILES = {"app/__init__.py": "", "app/store.py": BASE}
STORE = "app/store.py::Store"


def states(result):
    return {id: s["state"] for id, s in result["symbols"].items() if s["state"] != "grey"}


def reasons(result, id):
    return result["symbols"][id]["reasons"]


@pytest.mark.parametrize("old, new", [
    ("# add them", "# add the two"),
    ('"""Keeps things."""', '"""Stores things."""'),
    ("total = item + retries", "total = (item  +  retries)"),
    ('name = "a"', "name = 'a'"),
    ("return total", "return (total)"),
    ("total = item + retries", "total = (item + retries)"),
    ("def save(self, item, retries=1):", "def save(\n        self,\n        item,\n        retries=1,\n    ):"),
    ("def load(self):", "# loading\n    def load(self):"),
])
def test_negligible_changes_stay_grey(repo, old, new):
    repo.commit(FILES)
    repo.write({"app/store.py": BASE.replace(old, new)})
    assert states(repo.compare()) == {}


@pytest.mark.parametrize("old, new, id, state, reason", [
    ("total = item + retries", "total = item - retries", f"{STORE}.save", "orange", "Code changed"),
    ("retries=1", "retries=2", f"{STORE}.save", "red", "Signature changed"),
    ("class Store:", "class Store(Base):", STORE, "red", "Signature changed"),
    ("LIMIT = 10", "LIMIT = 11", "app/store.py::LIMIT", "red", "Constant value changed"),
    ('name = "a"', 'name = "b"', "app/store.py::name", "orange", "Code changed"),
    ("import os", "import os\nimport sys", "app/store.py", "orange", "Code changed"),
    ("import os", "import os\nimport requests", "app/store.py", "red", "New dependency: requests"),
    ("return total", "return eval(total)", f"{STORE}.save", "red", "Security: Runs code built at run time"),
])
def test_one_change(repo, old, new, id, state, reason):
    repo.commit(FILES)
    repo.write({"app/store.py": BASE.replace(old, new)})
    result = repo.compare()
    assert states(result) == {id: state}
    assert reason in reasons(result, id)


@pytest.mark.parametrize("old, new", [
    ("return a, b", "return (a, b)"),
    ("a, b = b, a", "(a, b) = (b, a)"),
])
def test_brackets_around_tuples_are_negligible(repo, old, new):
    text = "def swap(a, b):\n    a, b = b, a\n    return a, b\n"
    repo.commit({"m.py": text})
    repo.write({"m.py": text.replace(old, new)})
    assert states(repo.compare()) == {}


def test_counts_roll_up(repo):
    repo.commit(FILES)
    repo.write({"app/store.py": BASE.replace("retries=1", "retries=2")})
    symbols = repo.compare()["symbols"]
    assert symbols["app"]["inside"] == {"red": 1, "orange": 0}
    assert symbols["app"]["state"] == "grey"


@pytest.mark.parametrize("git", [False, True], ids=["no git", "no commits"])
def test_no_baseline_means_all_new(repo, git):
    if git:
        repo.git("init", "-q")
    repo.write(FILES)
    result = repo.compare()
    assert set(states(result)) == set(result["symbols"])
    assert result["removed"] == []


def test_untracked_and_ignored_files(repo):
    repo.commit({**FILES, ".gitignore": "skipped.py\n"})
    repo.write({"app/extra.py": "x = 1\n", "skipped.py": "y = 1\n"})
    assert set(states(repo.compare())) == {"app/extra.py", "app/extra.py::x"}


def test_removed_symbols_are_listed_apart(repo):
    repo.commit(FILES)
    repo.write({"app/store.py": BASE.partition("    def load")[0]})
    result = repo.compare()
    assert [s["id"] for s in result["removed"]] == [f"{STORE}.load"]
    assert f"{STORE}.load" not in result["symbols"]


def test_unreadable_file_keeps_its_symbols(repo):
    repo.commit(FILES)
    repo.write({"app/store.py": BASE + "def (:\n"})
    result = repo.compare()
    assert result["removed"] == []
    assert result["symbols"][f"{STORE}.save"]["unreadable"]
    [entry] = result["files"]
    assert (entry["path"], entry["problem"], entry["added"]) == ("app/store.py", True, 1)


def test_other_files_are_never_dropped(repo):
    repo.commit({**FILES, "notes.md": "a\n", "pyproject.toml": "[project]\n"})
    repo.write({"notes.md": "b\nc\n", "tests/test_store.py": "def test_x(): pass\n",
                "pyproject.toml": '[project]\ndependencies = ["rich>=1"]\n'})
    result = repo.compare()
    files = {f["path"]: f for f in result["files"]}
    assert (files["notes.md"]["added"], files["notes.md"]["deleted"]) == (2, 1)
    assert files["tests/test_store.py"]["role"] == "test"
    assert files["pyproject.toml"]["state"] == "red"
    assert not any(s["test"] for s in result["symbols"].values())


def test_between_two_revisions(repo):
    repo.commit(FILES)
    repo.commit({"app/store.py": BASE.replace("LIMIT = 10", "LIMIT = 11")})
    repo.write({"app/store.py": "broken (\n"})
    assert states(repo.compare("HEAD~1", "HEAD")) == {"app/store.py::LIMIT": "red"}


def test_repository_is_not_written_to(repo):
    repo.commit(FILES)
    repo.write({"app/store.py": BASE + "extra = 1\n", "app/new.py": "y = 1\n"})

    def fingerprint():
        return {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in repo.path.rglob("*") if p.is_file()}

    before = fingerprint()
    repo.compare()
    assert fingerprint() == before


def test_symbols_are_named_in_the_language_of_the_code(repo):
    repo.write({"app/__init__.py": "", "app/m.py": (
        "LIMIT = 1\nname = 2\n\n\ndef f():\n    pass\n\n\nclass C:\n    x = 1\n\n"
        "    def g(self):\n        pass\n\n    @property\n    def p(self):\n        return 1\n")})
    terms = {s["name"]: s["term"] for s in repo.compare()["symbols"].values()}
    assert terms == {"app": "package", "m": "module", "LIMIT": "constant", "name": "variable",
                     "f": "function", "C": "class", "x": "attribute", "g": "method",
                     "p": "property"}


def test_windows_line_endings_are_not_a_change(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                        "-c", "core.autocrlf=true", *args], check=True, capture_output=True)

    files = {"m.py": 'X = """a\nb"""\n\n\ndef f():\n    # note\n    return 1\n',
             "tests/test_m.py": "def test_f():\n    pass\n"}
    (tmp_path / "tests").mkdir()
    for name, text in files.items():
        (tmp_path / name).write_bytes(text.encode())
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "first")
    for name, text in files.items():
        (tmp_path / name).write_bytes(text.replace("\n", "\r\n").encode())

    with Plugins() as plugin:
        world = World(1, tmp_path, plugin)
        assert [s["reasons"] for s in world.diff["symbols"].values() if s["reasons"]] == []
        assert world.diff["files"] == []
        world.close()
