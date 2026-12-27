"""Accepting code and requesting changes, up to what the agent is told."""

import subprocess
import threading
from types import SimpleNamespace

import pytest

from terracognita import daemon, messages, review
from terracognita.server import make_server
from terracognita.world import World
from test_messages import send

CODE = """\
class Store:
    def save(self):
        return 1

    def load(self):
        return 2


def helper():
    return 3
"""
SAVE, STORE, HELPER = "store.py::Store.save", "store.py::Store", "store.py::helper"


@pytest.fixture
def look(repo, tmp_path, monkeypatch):
    """Look at the repository after changing some files."""
    monkeypatch.setattr(daemon, "STATE", tmp_path / "state")
    repo.commit({"store.py": CODE, "notes.txt": "a\n", "old.py": "def gone():\n    pass\n"})
    repo.write({"old.py": ""})

    def look(**files):
        repo.write({name.replace("_", "."): text for name, text in files.items()})
        world = World(1, repo.path, repo.plugin)
        world.close()
        return world

    look.repo = repo.path.resolve()
    return look


def marks(look, world):
    return review.show(look.repo, world)["marks"]


def ask_for(look, world, about, text="Rename it"):
    review.request(look.repo, world, about, "function in store.py", "   3 + return 1", text)


def test_accepted_until_it_changes(look):
    world = look(store_py=CODE.replace("return 1", "return 10"), notes_txt="b\n")
    review.accept(look.repo, world, [SAVE, STORE, "notes.txt", "old.py::gone"])
    everything = {SAVE: "accepted", STORE: "accepted", "notes.txt": "accepted",
                  "old.py::gone": "accepted"}
    assert marks(look, world) == everything
    # Something else changing makes no difference, even something inside the class.
    after = CODE.replace("return 1", "return 10").replace("return 2", "return 20")
    assert marks(look, look(store_py=after)) == everything
    after = after.replace("return 10", "return 10  # ten")
    assert marks(look, look(store_py=after, notes_txt="c\n")) == {
        STORE: "accepted", "old.py::gone": "accepted"}


def test_undo(look):
    world = look()
    review.accept(look.repo, world, [SAVE, HELPER])
    review.undo(look.repo, [SAVE])
    assert marks(look, world) == {HELPER: "accepted"}


def test_what_is_not_there_cannot_be_accepted(look):
    with pytest.raises(KeyError):
        review.accept(look.repo, look(), [SAVE, "nowhere"])
    assert marks(look, look()) == {}


def test_a_request_counts_until_anything_inside_changes(look):
    world = look()
    ask_for(look, world, STORE)
    assert marks(look, world) == {STORE: "requested"}
    assert marks(look, look(store_py=CODE.replace("return 3", "return 30"))) == {STORE: "requested"}
    assert marks(look, look(store_py=CODE.replace("return 2", "return 20"))) == {}
    assert len(review.show(look.repo, world)["requests"]) == 1  # still to be sent


def test_submit(look):
    world = look()
    ask_for(look, world, SAVE)
    ask_for(look, world, HELPER, "Not this one")
    unwanted = review.show(look.repo, world)["requests"][1]["id"]
    review.remove(look.repo, unwanted)
    assert messages.everything(look.repo) == []  # nothing goes until it is submitted

    review.submit(look.repo, world)
    shown = review.show(look.repo, world)
    assert shown == {"marks": {SAVE: "sent"}, "requests": []}
    text = messages.deliver(look.repo)
    for part in ("Review 1", f"1. {SAVE}", "+ return 1", "Rename it",
                 "Make the changes", "--no-open --highlights FILE"):
        assert part in text
    assert "Not this one" not in text and "For each question" not in text

    ask_for(look, world, HELPER)
    with pytest.raises(ValueError, match="not finished"):
        review.submit(look.repo, world)
    messages.answer(look.repo, 1, "I left it")
    assert marks(look, world)[SAVE] == "answered"  # and unchanged, so the reader can see that
    review.undo(look.repo, [SAVE])
    assert marks(look, world) == {HELPER: "requested"}


def test_the_agent_is_not_told_what_the_reader_is_done_with(look):
    world = look()
    review.accept(look.repo, world, [STORE])
    with pytest.raises(ValueError, match="nothing to submit"):
        review.submit(look.repo, world)
    ask_for(look, world, SAVE)
    review.submit(look.repo, world)
    text = messages.deliver(look.repo)
    assert SAVE in text and "accept" not in text.lower()
    assert marks(look, world) == {STORE: "accepted", SAVE: "sent"}


def test_a_withdrawn_review_goes_back_to_the_log(look):
    world = look()
    ask_for(look, world, SAVE)
    review.submit(look.repo, world)
    review.withdraw(look.repo, 1)
    assert messages.deliver(look.repo) is None
    assert len(review.show(look.repo, world)["requests"]) == 1
    review.submit(look.repo, world)
    messages.answer(look.repo, 2, "Done")
    review.withdraw(look.repo, 2)  # closing the answer does not send it all again
    assert review.show(look.repo, world)["requests"] == []


def test_a_commit_clears_a_finished_review(look):
    world = look()
    ask_for(look, world, SAVE)
    review.submit(look.repo, world)
    messages.answer(look.repo, 1, "Done")
    ask_for(look, world, HELPER, "Not sent yet")
    messages.ask(look.repo, world.compared, SAVE, "", "", "Still open?")
    review.clear(look.repo, world)
    assert [m["id"] for m in messages.everything(look.repo)] == [1, 2]
    subprocess.run(["git", "-C", str(look.repo), "-c", "user.name=t", "-c",
                    "user.email=t@example.invalid", "commit", "-qam", "x"], check=True)
    world = look()
    review.clear(look.repo, world)
    assert [m["text"] for m in messages.everything(look.repo)] == ["Still open?"]
    with review.opened(look.repo) as kept:
        assert [r["text"] for r in kept["requests"]] == ["Not sent yet"]


def test_the_same_revisions_are_compared_afterwards(look):
    with daemon.claim(look.repo):
        daemon.publish(look.repo, **{"from": "main", "to": None})
        assert f'terracognita "{look.repo}" --from=main --no-open' in messages.highlight(look.repo)


def test_from_the_page(look):
    world = look()
    application = SimpleNamespace(repo=look.repo, current=lambda id: world if id == 1 else None)
    server = make_server(application)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def post(action, world=1, **data):
        return send(port, body={"world": world, **data}, path=f"/api/{action}")[0]

    request = {"about": HELPER, "where": "", "quote": "", "text": "Why?"}
    try:
        assert post("accept", ids=[SAVE]) == 200
        assert post("accept", world=9, ids=[HELPER]) == 409  # not the code on the page
        assert post("accept", ids=["nowhere"]) == 400
        assert post("request", **request) == 200
        assert post("request", **request | {"text": " "}) == 400
        assert post("nothing") == 404
        assert marks(look, world) == {SAVE: "accepted", HELPER: "requested"}
        assert post("submit") == 200
        assert post("withdraw", id=1) == 200
        assert post("remove", id=review.show(look.repo, world)["requests"][0]["id"]) == 200
        assert post("undo", ids=[SAVE]) == 200
        assert marks(look, world) == {}
    finally:
        server.shutdown()
        server.server_close()
