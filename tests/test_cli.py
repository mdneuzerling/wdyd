"""The commands that start, list and stop background servers."""

import json
import os
import subprocess
import sys
import urllib.request

import pytest


@pytest.fixture
def run(tmp_path):
    """Run the command line with its own record of servers."""
    environment = os.environ | {"XDG_STATE_HOME": str(tmp_path / "state")}

    def run(*arguments):
        return subprocess.run(
            [sys.executable, "-P", "-m", "terracognita", *arguments], env=environment,
            cwd=tmp_path, capture_output=True, text=True, timeout=60)

    yield run
    run("stop")


def address(result):
    assert result.returncode == 0, result.stderr
    return result.stdout.split()[2]


def test_background_server(run, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    # Files in the analysed repository must never be imported.
    (repo / "json.py").write_text("raise SystemExit('the repository was executed')\n")

    assert "No servers" in run("status").stdout
    url = address(run("repo", "--no-open"))
    with urllib.request.urlopen(url) as page:
        assert page.status == 200
    assert address(run(str(repo), "--no-open")) == url  # the same server again
    assert str(repo) in run("status").stdout
    assert "already running" in run("serve", "repo").stderr

    # Another comparison replaces the server, on the same port.
    assert address(run("repo", "--from=HEAD~1", "--no-open")) == url
    assert "from HEAD~1" in run("status").stdout

    assert "Stopped" in run("stop").stdout
    assert "No servers" in run("status").stdout
    with pytest.raises(OSError):
        urllib.request.urlopen(url)


def test_highlights(run, tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "a.py").write_text("def f():\n    pass\n")
    file = tmp_path / "highlights.json"
    file.write_text('{"a.py::g": "Look"}')
    result = run("repo", "--no-open", "--highlights", str(file))
    assert result.returncode == 1
    assert "a.py::g is not on the globe" in result.stderr
    assert "No servers" in run("status").stdout

    file.write_text('{"a.py::f": "Look"}')
    result = run("repo", "--no-open", "--highlights", str(file))
    assert "Highlighted: 1" in result.stdout, result.stderr
    assert "terracognita wait" in result.stdout
    url = result.stdout.split("Terra Cognita: ")[1].split()[0]
    with urllib.request.urlopen(f"{url}api/world") as reply:
        symbol = json.load(reply)["symbols"]["a.py::f"]
    assert symbol["state"] == "red"
    assert symbol["reasons"][0] == "Look"
