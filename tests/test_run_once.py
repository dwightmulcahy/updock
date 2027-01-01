"""UPDOCK_RUN_ONCE / --run-once: one run, a JSON summary line, an exit code."""
import json
import sys
from unittest.mock import MagicMock

import pytest

import app.__main__ as entry
from app import main


@pytest.fixture
def up(monkeypatch):
    m = MagicMock()
    m.last_run = {}
    monkeypatch.setattr(main, "up", m)
    monkeypatch.setattr(main, "WINDOW", None)
    monkeypatch.setattr(main, "AUTO_UPDATE", True)
    monkeypatch.setattr(main, "PRUNE", False)
    monkeypatch.setattr(main.NOTIFIER, "threaded", True)
    return m


def _summary(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_ok_run(up, capsys):
    def run(update, skip_own_schedule):
        up.last_run = {"duration": 3.14159, "total": 3, "results": {"up-to-date": 2, "updated": 1}}
    up.run_all.side_effect = run
    assert main.run_once() == 0
    up.run_all.assert_called_once_with(True, skip_own_schedule=False)  # own schedules too
    assert main.NOTIFIER.threaded is False  # sent before exiting
    assert _summary(capsys) == {"event": "run-once", "ok": True, "update": True, "duration": 3.1,
                                "containers": 3, "results": {"up-to-date": 2, "updated": 1},
                                "failed": 0, "error": None}
    up.prune_unused.assert_not_called()


def test_a_failed_container_exits_1(up, capsys, monkeypatch):
    monkeypatch.setattr(main, "PRUNE", True)
    up.last_run = {"duration": 1, "total": 4,
                   "results": {"updated": 1, "error": 1, "rolled-back": 1, "held": 1}}
    assert main.run_once() == 1
    s = _summary(capsys)
    assert (s["ok"], s["failed"], s["error"]) == (False, 2, None)
    up.prune_unused.assert_called_once()


def test_a_failed_run_exits_1(up, capsys):
    up.run_all.side_effect = RuntimeError("Docker went away")
    assert main.run_once() == 1
    s = _summary(capsys)
    assert (s["ok"], s["error"], s["containers"], s["results"]) == (False, "Docker went away", 0, {})


def test_entry_point(monkeypatch):
    monkeypatch.setattr(main, "run_once", lambda: 7)
    monkeypatch.delenv("UPDOCK_RUN_ONCE", raising=False)
    assert entry.main(["--run-once"]) == 7
    monkeypatch.setenv("UPDOCK_RUN_ONCE", "true")
    assert entry.main([]) == 7
    served = {}
    monkeypatch.setitem(sys.modules, "uvicorn", MagicMock(run=lambda *a, **k: served.update(a=a, k=k)))
    monkeypatch.setenv("UPDOCK_RUN_ONCE", "0")
    monkeypatch.setattr(sys, "argv", ["app"])
    assert entry.main() == 0
    assert served == {"a": ("app.main:app",), "k": {"host": "0.0.0.0", "port": 8080,
                                                   "timeout_graceful_shutdown": 5}}
