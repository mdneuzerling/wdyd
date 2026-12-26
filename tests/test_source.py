import json
import threading
import urllib.error
import urllib.request

import pytest

from terracognita import source
from terracognita.server import Application, make_server
from terracognita.world import World

BASE = '''\
from typing import overload

LIMIT = 1


@cached
def total(items):
    # add them up
    return sum(items)


class Store:
    def save(self, item):
        return item


@overload
def pick(a: int): ...
x = 0
@overload
def pick(a: str): ...
'''


@pytest.fixture
def world(repo, plugin):
    made = []

    def build(changes):
        repo.commit({"app/store.py": BASE})
        repo.write(changes)
        made.append(World(1, repo.path, plugin))
        return made[-1]

    yield build
    for item in made:
        item.close()


def marked(result):
    return [(r["mark"], r["old"], r["new"], r["text"]) for r in result["rows"]]


def test_a_changed_definition_shows_like_a_git_diff(world):
    built = world({"app/store.py": BASE.replace("sum(items)", "sum(items) + 1")})
    assert marked(built.source("app/store.py::total")) == [
        (" ", 6, 6, "@cached"),
        (" ", 7, 7, "def total(items):"),
        (" ", 8, 8, "    # add them up"),
        ("-", 9, None, "    return sum(items)"),
        ("+", None, 9, "    return sum(items) + 1"),
    ]


def test_new_and_removed_definitions(world):
    built = world({"app/store.py": BASE.replace("LIMIT = 1", "OTHER = 2")})
    assert marked(built.source("app/store.py::OTHER")) == [("+", None, 3, "OTHER = 2")]
    assert marked(built.source("app/store.py::LIMIT")) == [("-", 3, None, "LIMIT = 1")]


def test_each_part_of_a_repeated_definition_is_shown(world):
    result = world({}).source("app/store.py::pick")
    assert [r["mark"] for r in result["rows"]] == [" ", " ", "gap", " ", " "]


def test_a_module_and_a_class_are_shown_whole(world):
    built = world({})
    assert len(built.source("app/store.py")["rows"]) == len(BASE.splitlines())
    assert [r["text"] for r in built.source("app/store.py::Store")["rows"]] == [
        "class Store:", "    def save(self, item):", "        return item"]


def test_an_unreadable_file_is_shown_whole(world):
    built = world({"app/store.py": BASE + "def (:\n"})
    result = built.source("app/store.py::total")
    assert "could not be read" in result["note"]
    assert marked(result)[-1] == ("+", None, len(BASE.splitlines()) + 1, "def (:")


def test_later_edits_do_not_move_the_lines(world, repo):
    built = world({})
    repo.write({"app/store.py": "# moved\n" + BASE})
    assert built.source("app/store.py::LIMIT")["rows"][0]["text"] == "LIMIT = 1"


def test_the_server_only_answers_for_symbols_it_knows(repo):
    repo.commit({"app/store.py": BASE, "secret.txt": "no"})
    application = Application(repo.path)
    server = make_server(application)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()

    def get(path):
        url = f"http://127.0.0.1:{server.server_address[1]}{path}"
        with urllib.request.urlopen(url) as response:
            return json.load(response)

    try:
        world = get("/api/world")["id"]
        assert get(f"/api/source?world={world}&id=app/store.py::LIMIT")["rows"]
        for path, status in [(f"/api/source?world={world}&id=secret.txt", 404),
                             (f"/api/source?world={world}&file=secret.txt", 404),
                             (f"/api/source?world={world}&file=../secret.txt", 404),
                             (f"/api/source?world={world + 1}&id=app/store.py", 409)]:
            with pytest.raises(urllib.error.HTTPError) as error:
                get(path)
            assert error.value.code == status
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        application.close()


def test_code_is_coloured_as_part_of_its_whole_file():
    data = b'x = """\r\ndef not_code\r\n"""\r\n'
    [(_, text, parts)] = source.lines(data, [[2, 2]], "a.py")
    assert parts == [["string", "def not_code"]] and text == b"def not_code"


def test_colouring_never_changes_the_text(world):
    built = world({"app/store.py": BASE.replace("LIMIT = 1", "LIMIT = 'two'  # \t<b>")})
    for row in built.source("app/store.py")["rows"]:
        assert "".join(text for _, text, *_ in row["parts"]) == row["text"]


def test_a_file_of_an_unknown_type_is_left_plain():
    assert source.highlight(b"def a\n", "a.unknown")[0] == [[None, "def a"]]


def test_files_off_the_globe_are_shown_whole(world):
    built = world({"tests/test_store.py": "def test_a():\n    pass\n", "data.bin": "a\0b"})
    result = built.file("tests/test_store.py")
    assert [r["mark"] for r in result["rows"]] == ["+", "+"] and result["term"] == "test"
    assert "binary" in built.file("data.bin")["note"]
    assert built.file("app/store.py") is None  # unchanged, so not listed


def test_a_removed_file_is_all_taken_out(repo, plugin):
    repo.commit({"notes.txt": "one\ntwo\n"})
    (repo.path / "notes.txt").unlink()
    built = World(1, repo.path, plugin)
    assert [r["mark"] for r in built.file("notes.txt")["rows"]] == ["-", "-"]
    built.close()
