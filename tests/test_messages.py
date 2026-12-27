"""Questions from the page, and how they reach an agent and are answered."""

import http.client
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from terracognita import daemon, messages
from terracognita.server import make_server

NOW = ["HEAD (1)", "working tree"]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon, "STATE", tmp_path / "state")
    monkeypatch.setattr(messages, "POLL", 0.02)
    (tmp_path / "repo").mkdir()
    return (tmp_path / "repo").resolve()


@pytest.fixture
def running(repo):
    with daemon.claim(repo):
        yield repo


def until(test):
    deadline = time.monotonic() + 10
    while not test():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def start_waiting(repo):
    """Wait on another thread. Its result is put in the list that is returned."""
    result = []
    thread = threading.Thread(target=lambda: result.append(messages.wait(repo)), daemon=True)
    thread.start()
    return thread, result


def test_waiting_ends_with_a_question(running):
    assert not messages.listening(running)
    thread, result = start_waiting(running)
    until(lambda: messages.listening(running))
    messages.ask(running, NOW, "a.py::f", "function in a.py", "   1 + x = 1", "Why not a float?")
    thread.join(10)
    for part in ("Question 1, about a.py::f", "function in a.py", "       1 + x = 1", "Why not a float?",
                 f'terracognita reply "{running}" NUMBER FILE'):
        assert part in result[0]
    assert not messages.listening(running)
    assert messages.everything(running)[0]["delivered"]


def test_a_question_is_repeated_until_it_is_answered(running):
    messages.ask(running, NOW, "a.py", "", "", "One?")
    messages.ask(running, NOW, "a.py", "", "", "Two?")
    assert "One?" in messages.wait(running)
    assert messages.answer(running, 1, "Yes") == [2]
    text = messages.wait(running)
    assert "Two?" in text and "One?" not in text
    assert messages.answer(running, 1, "No") is None  # answered already
    assert messages.answer(running, 9, "?") is None
    assert messages.answer(running, 2, "Yes") == []
    assert [m["answer"] for m in messages.everything(running)] == ["Yes", "Yes"]


def test_the_latest_to_wait_takes_over(running):
    first, replaced = start_waiting(running)
    until(lambda: messages.listening(running))
    second, result = start_waiting(running)
    first.join(10)
    assert "taken over" in replaced[0]
    messages.ask(running, NOW, "a.py", "", "", "Still there?")
    second.join(10)
    assert "Still there?" in result[0]


def test_waiting_ends_if_the_server_stays_away(repo, monkeypatch):
    monkeypatch.setattr(messages, "GONE", 0.1)
    assert "was stopped" in messages.wait(repo)


def test_answers_are_cleared_when_the_revision_moves_on(repo):
    for compared in (NOW, NOW, ["main (1)", "working tree"], NOW, NOW):
        messages.ask(repo, compared, "a.py", "", "", "?")

    def left():
        return [m["id"] for m in messages.everything(repo)]

    messages.answer(repo, 1, "Yes")
    messages.answer(repo, 3, "Yes")
    messages.withdraw(repo, 4)
    messages.clear(repo, NOW)
    messages.clear(repo, ["main (1)", "working tree"])  # only glancing at another comparison
    assert left() == [1, 2, 3, 4, 5]
    messages.clear(repo, ["HEAD (2)", "working tree"])
    assert left() == [2, 3, 5]  # the unanswered ones stay, and so does the one about main
    for id in (2, 5):
        messages.answer(repo, id, "Yes")
    messages.clear(repo, ["HEAD (3)", "working tree"])
    messages.ask(repo, NOW, "a.py", "", "", "?")
    assert left() == [3, 5, 6]  # no ID is used twice


def test_questions_asked_at_once_are_all_kept(repo):
    threads = [threading.Thread(target=messages.ask, args=(repo, NOW, "a.py", "", "", str(n)))
               for n in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    kept = messages.everything(repo)
    assert [m["id"] for m in kept] == list(range(1, 21))
    assert {m["text"] for m in kept} == {str(n) for n in range(20)}


@pytest.fixture
def server(repo):
    server = make_server(SimpleNamespace(repo=repo, current=lambda id: None))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def send(port, method="POST", body=None, path=None, **headers):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    sent = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
    sent |= {name.replace("_", "-"): value for name, value in headers.items()}
    path = path or ("/api/ask" if method == "POST" else "/api/messages")
    connection.request(method, path, None if body is None else json.dumps(body),
                       {name: value for name, value in sent.items() if value is not None})
    reply = connection.getresponse()
    data = reply.read()
    connection.close()
    return reply.status, data


QUESTION = {"compared": ["HEAD (1)", "working tree"], "about": "a.py::f", "where": "function in a.py", "quote": "", "text": "Why?"}


def test_the_page_can_ask(server, repo):
    assert send(server, body=QUESTION)[0] == 200
    status, reply = send(server, "GET")
    assert json.loads(reply) == {"listening": False, "wait": f'terracognita wait "{repo}"',
                                 "messages": messages.everything(repo), "review": None}
    assert messages.everything(repo)[0]["text"] == "Why?"


def test_a_withdrawn_question_is_gone_for_good(server, repo):
    send(server, body=QUESTION)
    assert send(server, body={"id": 1}, path="/api/withdraw", Origin="http://evil.example")[0] == 403
    assert send(server, body={"id": 1}, path="/api/withdraw")[0] == 200
    assert json.loads(send(server, "GET")[1])["messages"] == []
    assert messages.deliver(repo) is None
    assert messages.answer(repo, 1, "Too late") is None
    send(server, body=QUESTION)
    assert messages.everything(repo)[-1]["id"] == 2  # not 1 again


@pytest.mark.parametrize("headers, status", [
    ({"Origin": "http://evil.example"}, 403),
    ({"Origin": "null"}, 403),
    ({"Origin": None}, 403),
    ({"Origin": "http://evil.example", "Host": "evil.example"}, 403),
    ({"Content_Type": "text/plain"}, 415),
])
def test_other_websites_cannot_ask(server, repo, headers, status):
    assert send(server, body=QUESTION, **headers)[0] == status
    assert messages.everything(repo) == []


@pytest.mark.parametrize("body", [
    [], {}, QUESTION | {"text": " \n"}, QUESTION | {"quote": None}, QUESTION | {"text": 1}])
def test_what_is_not_a_question_is_refused(server, repo, body):
    assert send(server, body=body)[0] == 400
    assert messages.everything(repo) == []


def test_command_line(tmp_path):
    """The whole way round, through a real server."""
    environment = os.environ | {"XDG_STATE_HOME": str(tmp_path / "state"),
                                "PYTHONIOENCODING": "ascii"}  # as unhelpful as Windows can be
    command = [sys.executable, "-P", "-m", "terracognita"]
    options = {"env": environment, "cwd": tmp_path, "text": True, "encoding": "utf-8"}

    def run(*arguments):
        return subprocess.run([*command, *arguments], capture_output=True, timeout=60, **options)

    (tmp_path / "repo").mkdir()
    assert "is not running" in run("wait", "repo").stderr
    try:
        port = int(run("repo", "--no-open").stdout.strip(" /\n").split(":")[-1])
        waiting = subprocess.Popen([*command, "wait", "repo"], stdout=subprocess.PIPE, **options)
        until(lambda: json.loads(send(port, "GET")[1])["listening"])
        send(port, body=QUESTION | {"text": "Pourquoi, là?"})
        assert "Pourquoi, là?" in waiting.communicate(timeout=10)[0]

        answer = tmp_path / "answer.txt"
        answer.write_text(" \n")
        assert "is empty" in run("reply", "repo", "1", str(answer)).stderr
        answer.write_text("Voilà", "utf-8-sig")
        assert "Answered message 1" in run("reply", "repo", "1", str(answer)).stdout
        assert "no open message 1" in run("reply", "repo", "1", str(answer)).stderr
        assert json.loads(send(port, "GET")[1])["messages"][0]["answer"] == "Voilà"
    finally:
        run("stop")
