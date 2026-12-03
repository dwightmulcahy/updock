import threading
from collections import defaultdict
from unittest.mock import MagicMock

import pytest

from app import watcher
from app.watcher import StartWatcher


def entry(name, cid, eligible=True):
    return {"Names": [f"/{name}"], "Id": cid, "ok": eligible}


@pytest.fixture
def up():
    m = MagicMock()
    m.queue = set()
    m.own_starts = set()
    m.eligible.side_effect = lambda c: c["ok"]
    m.locks = defaultdict(threading.Lock)
    m.d.containers.return_value = [entry("web", "a1"), entry("db", "b1")]
    return m


def test_only_new_or_recreated_containers_are_checked(up):
    w = StartWatcher(up)
    w.snapshot()
    assert w.started("web", "a1") is False            # already running when Updock started
    up.d.containers.return_value = [entry("web", "a2"), entry("db", "b1"), entry("new", "n1"),
                                    entry("skip", "s1", eligible=False)]
    assert w.started("web", "a2") is True             # recreated (compose up)
    assert w.started("web", "a2") is False            # plain restart: same ID
    assert w.started("new", "n1") is True
    assert w.started("skip", "s1") is False           # excluded
    assert w.started("gone", "g1") is False           # vanished before we looked
    assert w.started("web-updock-old", "o1") is False
    assert w.started("", "x") is False
    up.queue.add("db")
    assert w.started("db", "b2") is False             # part of a run
    with up.locks["new"]:
        assert w.started("new", "n2") is False        # Updock is updating it
    assert [c.args for c in up.background_check.call_args_list] == [("web",), ("new",)]
    assert up._log.call_args.kwargs == {"container": "new", "event": "check"}


def test_follow_events(up):
    w = StartWatcher(up)
    w.snapshot()
    up.d.containers.return_value = [entry("web", "a1"), entry("db", "b1"), entry("new", "n1")]
    up.d.events.return_value = iter([{"id": "n1", "Actor": {"ID": "n1", "Attributes": {"name": "new"}}},
                                     {"Actor": {"ID": "b1", "Attributes": {"name": "db"}}}, {}])
    w.follow()
    assert w.mode == "events"
    up.background_check.assert_called_once_with("new")
    up.d.events.assert_called_once_with({"type": ["container"], "event": ["start"]})


def test_run_falls_back_to_polling(up, monkeypatch, caplog):
    w = StartWatcher(up)
    waits = []

    def wait(t):
        waits.append(t)
        if len(waits) == 2:
            up.d.containers.side_effect = RuntimeError("proxy down")  # scan fails once
        return len(waits) > 3
    monkeypatch.setattr(w.stop, "wait", wait)
    up.d.events.side_effect = RuntimeError("403 Forbidden")
    up.d.containers.return_value = [entry("web", "a1")]
    with caplog.at_level("INFO", logger="updock"):
        w.run()
    assert w.mode == "poll" and waits[:2] == [watcher.POLL, watcher.POLL]
    assert caplog.text.count("Docker events unavailable (403 Forbidden); polling every 60s") == 1
    assert "start watcher: proxy down" in caplog.text


def test_run_after_events_end_rescans_quickly(up, monkeypatch, caplog):
    w = StartWatcher(up)
    up.d.containers.side_effect = [RuntimeError("no docker"), [entry("web", "a1")]]
    up.d.events.return_value = iter([{"Actor": {"ID": "a1", "Attributes": {"name": "web"}}}])
    waits = []
    monkeypatch.setattr(w.stop, "wait", lambda t: waits.append(t) or True)
    w.run()
    assert waits == [5] and "can't list containers: no docker" in caplog.text
    up.background_check.assert_called_once_with("web")


def test_disabled_does_nothing(up):
    StartWatcher(up, enabled=False).run()
    up.d.containers.assert_not_called()


def test_follow_empty_stream(up):
    w = StartWatcher(up)
    up.d.events.return_value = iter([])
    w.follow()
    assert w.mode is None and not up.background_check.called


def test_run_returns_when_stopped(up):
    w = StartWatcher(up)
    w.stop.set()
    w.run()
    up.d.events.assert_not_called()


def test_updocks_own_recreates_are_not_new(up):
    w = StartWatcher(up)
    w.snapshot()
    up.own_starts.add("a2")
    up.d.containers.return_value = [entry("web", "a2")]
    assert w.started("web", "a2") is False and up.own_starts == set()
    assert w.known["web"] == "a2"
    up.background_check.assert_not_called()
