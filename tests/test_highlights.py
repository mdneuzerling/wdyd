"""What an agent says is urgent, in place of the rules."""

import contextlib
import json

import pytest

from terracognita import daemon, diff, highlights
from terracognita.world import World

STORE = '''\
LIMIT = 10


class Store:
    def save(self, item):
        return item

    def load(self):
        return self.save(1)


def helper():
    return LIMIT
'''
FILES = {"app/__init__.py": "", "app/store.py": STORE, "app/other.py": "def load():\n    pass\n",
         "tests/test_store.py": "def test_it():\n    pass\n", "notes.txt": "a\n"}


@pytest.fixture
def changed(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(daemon, "STATE", tmp_path / "state")
    # Starting the plugins is slow, so use the ones that are running.
    monkeypatch.setattr(highlights, "Plugins", lambda: contextlib.nullcontext(repo.plugin))
    repo.commit(FILES)
    repo.write({"app/store.py": STORE.replace("save(self, item)", "save(self, item, n)")
                                     .replace("LIMIT = 10", "LIMIT = 11"),
                "tests/test_store.py": "def test_it():\n    assert 1\n", "notes.txt": "b\n"})
    return repo


def save(repo, wanted, encoding="utf-8", from_rev=None):
    file = repo.path.parent / "highlights.json"
    file.write_text(wanted if isinstance(wanted, str) else json.dumps(wanted), encoding)
    return highlights.save(repo.path.resolve(), from_rev, None, file)


def look(repo):
    world = World(1, repo.path, repo.plugin)
    world.close()
    return world


@pytest.mark.parametrize("name, target", [
    ("app/store.py::Store.save", "app/store.py::Store.save"),
    ("app/store.py:Store.save", "app/store.py::Store.save"),
    (".\\app\\store.py:Store.save", "app/store.py::Store.save"),
    ("Store.load", "app/store.py::Store.load"),
    ("helper", "app/store.py::helper"),
    ("app/store.py", "app/store.py"),
    ("tests/test_store.py", "tests/test_store.py"),
    ("tests/test_store.py::test_it", "tests/test_store.py"),
    ("notes.txt", "notes.txt"),
])
def test_names(changed, name, target):
    assert save(changed, {name: "Look"}) == 1
    world = look(changed)
    assert world.highlights == {target: ["Look"]}
    shown = world.diff["symbols"] | {f["path"]: f for f in world.diff["files"]}
    assert shown[target]["state"] == diff.RED
    assert shown[target]["reasons"][0] == "Look"


def test_highlights_replace_the_rules_but_keep_their_reasons(changed):
    before = look(changed).diff["symbols"]
    assert before["app/store.py::LIMIT"]["state"] == diff.RED
    save(changed, {"helper": "Uses the limit"})
    symbols = look(changed).diff["symbols"]
    assert {id for id, s in symbols.items() if s["state"] == diff.RED} == {"app/store.py::helper"}
    assert symbols["app/store.py::LIMIT"]["state"] == diff.ORANGE
    assert symbols["app/store.py::LIMIT"]["reasons"] == ["Constant value changed"]
    assert symbols["app/store.py"]["inside"] == {diff.RED: 1, diff.ORANGE: 2}


def test_nothing_is_urgent_if_an_agent_says_so(changed):
    save(changed, {})
    assert diff.RED not in look(changed).counts()


@pytest.mark.parametrize("wanted, message", [
    ({"load": "?"}, "could be any of: app/other.py::load, app/store.py::Store.load"),
    ({"app/store.py::Stor.save": "?"}, "Did you mean: app/store.py::Store.save"),
    ({"helper": "fine", "nowhere_at_all": "?"}, "nowhere_at_all is not on the globe"),
    ({"app/__init__.py": "?"}, "is not on the globe"),
    (["helper"], "must hold one JSON object"),
    ({"helper": 1}, "must hold one JSON object"),
    ("{", "Could not read"),
])
def test_mistakes_are_explained_and_change_nothing(changed, wanted, message):
    save(changed, {"helper": "Kept"})
    with pytest.raises(highlights.HighlightError, match=message):
        save(changed, wanted)
    assert look(changed).highlights == {"app/store.py::helper": ["Kept"]}


def test_unknown_revision(changed):
    with pytest.raises(highlights.HighlightError, match="unknown revision: nope"):
        save(changed, {}, from_rev="nope")


def test_byte_order_mark_and_accents(changed):
    save(changed, '{"helper": "Voilà"}', encoding="utf-8-sig")
    assert look(changed).highlights == {"app/store.py::helper": ["Voilà"]}


def test_they_last_until_something_else_is_compared(changed):
    save(changed, {"helper": "Look"})
    changed.write({"app/other.py": "def load():\n    return 1\n"})
    assert look(changed).highlights
    changed.commit({})
    assert look(changed).highlights is None


def test_removed_code_still_in_use(changed):
    """References add their reasons, but do not decide what is urgent."""
    changed.commit({"app/user.py": "from app.store import helper\n\n\ndef use():\n    helper()\n"})
    changed.write({"app/store.py": STORE.split("\n\ndef helper")[0] + "\n"})
    save(changed, {"app/store.py::helper": "Gone on purpose"})
    world = World(1, changed.path, changed.plugin)
    world.references()
    world.close()
    removed, = world.diff["removed"]
    assert removed["state"] == diff.RED
    assert removed["reasons"][0] == "Gone on purpose"
    assert "still referenced by" in removed["reasons"][1]
    user = world.diff["symbols"]["app/user.py::use"]
    assert user["state"] == diff.GREY
    assert "Refers to helper, which was removed" in user["reasons"]
