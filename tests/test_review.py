"""review.py: sends nothing without a yes, and never reports a failed model as a review. No network."""

from __future__ import annotations

import http.client
import importlib.util
import io
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "plugins/second-agent/skills/second-agent/scripts/review.py"
spec = importlib.util.spec_from_file_location("review", SCRIPT)
assert spec and spec.loader
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)

    def git(*args):
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
        subprocess.run(["git", *identity, *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "main")
    (tmp_path / "app.py").write_text("old = 1\n")
    git("add", ".")
    git("commit", "-m", "one")
    git("checkout", "-b", "fix")
    (tmp_path / "app.py").write_text("new = {2}\n")
    git("commit", "-am", "two")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    return tmp_path


def run(monkeypatch, *args, content="finding", finish="stop"):
    sent = []

    def fake(request, timeout):
        sent.append(json.loads(request.data))
        answer = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(review.urllib.request, "urlopen", fake)
    monkeypatch.setattr(sys, "argv", ["review.py", "--problem", "p", "--models", "a/x,b/y", *args])
    try:
        review.main()
        return sent, None
    except SystemExit as stop:
        return sent, stop.code


@pytest.mark.parametrize("answer", ["", "n", "no"])
def test_sends_nothing_without_a_yes(repo, monkeypatch, answer):
    monkeypatch.setattr("builtins.input", lambda _: answer)
    assert run(monkeypatch) == ([], "Nothing sent.")


def test_sends_the_committed_diff_to_every_model(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("uncommitted = 3\n")
    sent, code = run(monkeypatch, "--yes")
    assert code is None
    assert sorted(body["model"] for body in sent) == ["a/x", "b/y"]
    for body in sent:
        assert "+new = {2}" in body["messages"][0]["content"]
        assert "uncommitted" not in body["messages"][0]["content"]
        assert body["provider"] == {"data_collection": "deny", "zdr": True}
    assert "test-key" not in capsys.readouterr().out


@pytest.mark.parametrize(("content", "finish"), [("", "stop"), (" \n", "stop"), (None, "stop"), ("half", "length")])
def test_an_unfinished_answer_is_not_a_review(repo, monkeypatch, content, finish):
    _, code = run(monkeypatch, "--yes", content=content, finish=finish)
    assert "2 of 2 models didn't finish" in code


def test_stops_when_there_is_nothing_to_review(repo, monkeypatch):
    sent, code = run(monkeypatch, "--yes", "--base", "fix")
    assert sent == []
    assert "Nothing committed" in code


def test_an_error_page_never_prints_the_key(repo, monkeypatch, capsys):
    def fake(request, timeout):
        assert "Authorization" not in request.headers  # only sent to the first host, never on a redirect
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, io.BytesIO(b"bad key: test-key"))

    monkeypatch.setattr(review.urllib.request, "urlopen", fake)
    monkeypatch.setattr(sys, "argv", ["review.py", "--problem", "p", "--models", "a/x", "--yes"])
    with pytest.raises(SystemExit, match="1 of 1 models"):
        review.main()
    out = capsys.readouterr().out
    assert "HTTP 401" in out
    assert "test-key" not in out


def test_one_broken_response_keeps_the_other_review(repo, monkeypatch, capsys):
    def fake(request, timeout):
        if json.loads(request.data)["model"] == "a/x":
            raise http.client.IncompleteRead(b"")
        return io.BytesIO(b'{"choices": [{"message": {"content": "kept"}, "finish_reason": "stop"}]}')

    monkeypatch.setattr(review.urllib.request, "urlopen", fake)
    monkeypatch.setattr(sys, "argv", ["review.py", "--problem", "p", "--models", "a/x,b/y", "--yes"])
    with pytest.raises(SystemExit, match="1 of 2 models"):
        review.main()
    assert "kept" in capsys.readouterr().out


def test_a_base_that_looks_like_an_option_is_refused(repo, monkeypatch):
    (repo / "app.py").write_text("uncommitted = 3\n")
    sent, code = run(monkeypatch, "--yes", "--base=--src-prefix=xyz")
    assert sent == []
    assert "failed" in code


def test_sends_a_saved_file_exactly_as_it_is(repo, monkeypatch, tmp_path_factory):
    saved = tmp_path_factory.mktemp("scan") / "prompt.txt"
    saved.write_text("already scanned\n")
    monkeypatch.setattr(sys, "argv", ["review.py", "--send", str(saved), "--models", "a/x", "--yes"])
    sent = []

    def fake(request, timeout):
        sent.append(json.loads(request.data)["messages"][0]["content"])
        return io.BytesIO(b'{"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}')

    monkeypatch.setattr(review.urllib.request, "urlopen", fake)
    review.main()
    assert sent == ["already scanned\n"]


def test_refuses_a_change_that_contains_the_key(repo, monkeypatch, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "new = {2}")
    for flag in ("--show", "--yes"):
        sent, code = run(monkeypatch, flag)
        assert sent == []
        assert "Nothing sent" in code
    assert "new = {2}" not in capsys.readouterr().out


def test_a_review_that_repeats_the_key_is_cleaned(repo, monkeypatch, capsys):
    run(monkeypatch, "--yes", content="I saw test-key")
    assert "test-key" not in capsys.readouterr().out


def test_show_prints_the_diff_without_sending(repo, monkeypatch, capsys):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert run(monkeypatch, "--show") == ([], None)
    assert "+new = {2}" in capsys.readouterr().out


def test_a_failed_request_never_prints_the_key(repo, monkeypatch, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "bad\nkey")
    monkeypatch.setattr(sys, "argv", ["review.py", "--problem", "p", "--models", "a/x", "--yes"])
    with pytest.raises(SystemExit, match="1 of 1 models"):
        review.main()
    assert "bad" not in capsys.readouterr().out


def test_reviews_the_whole_branch_from_a_subfolder(repo, monkeypatch):
    subprocess.run(["git", "config", "diff.relative", "true"], cwd=repo, check=True)
    (repo / "sub").mkdir()
    monkeypatch.chdir(repo / "sub")
    sent, _ = run(monkeypatch, "--yes")
    assert "+new = {2}" in sent[0]["messages"][0]["content"]
