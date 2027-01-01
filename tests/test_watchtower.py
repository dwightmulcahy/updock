"""Watchtower compatibility: com.centurylinklabs.watchtower.* labels and WATCHTOWER_* settings."""
import json
from unittest.mock import MagicMock

import httpx
import pytest
from test_docker_api import json_resp, mock_docker  # noqa: F401 (fixture)

from app import main, watchtower

WT = "com.centurylinklabs.watchtower."


def test_labels_mapped_and_updock_wins():
    labels = {WT + "enable": "false", WT + "monitor-only": "true", WT + "scope": "prod",
              WT + "depends-on": "db,cache", WT + "no-pull": "true",
              WT + "lifecycle.pre-update": "/backup.sh", WT + "lifecycle.pre-update-timeout": "5",
              WT + "lifecycle.post-update-timeout": "0", WT + "lifecycle.pre-check-timeout": "soon",
              "updock.scope": "mine", "foo": "bar"}
    out, added = watchtower.with_labels(labels)
    assert out["updock.enable"] == "false" and out["updock.monitor-only"] == "true"
    assert out["updock.scope"] == "mine"  # Updock's own label wins
    assert out["updock.depends-on"] == "db,cache" and out["updock.no-pull"] == "true"
    assert out["updock.hook.pre-update"] == "/backup.sh"
    assert out["updock.hook.pre-update-timeout"] == "5m"  # Watchtower: minutes
    assert out["updock.hook.post-update-timeout"] == "24h"  # 0 = no timeout
    assert out["updock.hook.pre-check-timeout"] == "soon"  # left for Updock to warn about
    assert "updock.scope" not in added and "updock.enable" in added and out["foo"] == "bar"
    assert watchtower.without_added(out) == labels  # only the container's own labels again
    assert watchtower.with_labels({"foo": "bar"}) == ({"foo": "bar"}, set())
    assert watchtower.with_labels(None) == (None, set()) and watchtower.without_added(None) is None
    assert watchtower.used_labels([{"Labels": labels}, {"Labels": {WT + "enable": "true"}},
                                   {"Labels": None}]) == {
        WT + "enable": 2, WT + "monitor-only": 1, WT + "scope": 1, WT + "depends-on": 1,
        WT + "no-pull": 1, WT + "lifecycle.pre-update": 1, WT + "lifecycle.pre-update-timeout": 1,
        WT + "lifecycle.post-update-timeout": 1, WT + "lifecycle.pre-check-timeout": 1}


def test_settings_mapped_unless_set():
    env = {"WATCHTOWER_SCHEDULE": "0 0 4 * * *", "WATCHTOWER_MONITOR_ONLY": "true",
           "WATCHTOWER_CLEANUP": "true", "UPDOCK_CLEANUP": "false",
           "WATCHTOWER_DISABLE_CONTAINERS": "a b,c", "WATCHTOWER_NOTIFICATION_URL": "ntfy://x/y",
           "WATCHTOWER_TIMEOUT": "30s", "WATCHTOWER_NO_PULL": " "}
    done = watchtower.apply_env(env)
    assert env["UPDOCK_SCHEDULE"] == "0 0 4 * * *" and env["UPDOCK_AUTO_UPDATE"] == "false"
    assert env["UPDOCK_CLEANUP"] == "false"  # set for Updock: untouched
    assert env["UPDOCK_EXCLUDE"] == "a,b,c" and env["UPDOCK_STOP_TIMEOUT"] == "30s"
    assert "UPDOCK_NO_PULL" not in env
    assert ("WATCHTOWER_NOTIFICATION_URL", "UPDOCK_NOTIFY_URLS", "***") in done
    assert ("WATCHTOWER_MONITOR_ONLY", "UPDOCK_AUTO_UPDATE", "false") in done
    assert len(done) == 5
    off = {"UPDOCK_WATCHTOWER_COMPAT": "false", "WATCHTOWER_SCHEDULE": "@daily"}
    assert watchtower.apply_env(off) == [] and "UPDOCK_SCHEDULE" not in off
    monitor = {"WATCHTOWER_MONITOR_ONLY": "false"}
    watchtower.apply_env(monitor)
    assert monitor["UPDOCK_AUTO_UPDATE"] == "true"


def test_docker_client_reads_them_and_recreates_without_them(mock_docker):  # noqa: F811
    d, s = mock_docker
    assert d.compat is True
    labels = {WT + "enable": "true", WT + "lifecycle.post-update": "echo hi"}
    created = {}

    def handler(r):
        if r.url.path == "/containers/json":
            return json_resp([{"Id": "a", "Labels": labels}, {"Id": "b", "Labels": None}])
        if r.url.path == "/containers/create":
            created.update(json.loads(r.content))
            return json_resp({"Id": "new"}, 201)
        return json_resp({"Id": "a", "Config": {"Labels": labels}})
    s["handler"] = handler
    assert d.containers(all=True)[0]["Labels"]["updock.enable"] == "true"
    ctr = d.inspect("a")
    assert ctr["Config"]["Labels"]["updock.hook.post-update"] == "echo hi"
    d.create("a", {"Image": "x", "Labels": {**ctr["Config"]["Labels"], "extra": "1"}})
    assert created["Labels"] == {**labels, "extra": "1"}
    d.compat = False
    assert "updock.enable" not in d.inspect("a")["Config"]["Labels"]
    d.create("a", {"Image": "x", "Labels": {"updock.enable": "true", WT + "enable": "true"}})
    assert created["Labels"] == {"updock.enable": "true", WT + "enable": "true"}


def test_off_by_setting(monkeypatch):
    monkeypatch.setenv("UPDOCK_WATCHTOWER_COMPAT", "false")
    from app.docker_api import Docker
    assert Docker().compat is False


def test_startup_log(monkeypatch, caplog):
    d = MagicMock(compat=True)
    d.containers.return_value = [{"Labels": {WT + "enable": "true"}},
                                 {"Labels": {WT + "enable": "x", WT + "lifecycle.pre-check-timeout": "1"}}]
    monkeypatch.setattr(main, "up", MagicMock(d=d))
    main.announce_watchtower_labels()
    assert f"Watchtower label {WT}enable on 2 containers read as updock.enable" in caplog.text
    assert "lifecycle.pre-check-timeout on 1 container read as updock.hook.pre-check-timeout" in caplog.text
    caplog.clear()
    d.containers.side_effect = httpx.ConnectError("down")
    main.announce_watchtower_labels()
    d.compat = False
    main.announce_watchtower_labels()
    assert caplog.text == ""


def test_settings_log_and_about(monkeypatch):
    import importlib
    import logging
    monkeypatch.setenv("WATCHTOWER_POLL_INTERVAL", "3600")
    monkeypatch.delenv("UPDOCK_INTERVAL", raising=False)
    seen = []
    monkeypatch.setattr(logging.Logger, "info", lambda self, msg, *a, **k: seen.append(msg % a))
    try:
        m = importlib.reload(main)
        assert m.INTERVAL == 3600
        assert "Watchtower setting WATCHTOWER_POLL_INTERVAL used as UPDOCK_INTERVAL=3600" in seen
    finally:
        monkeypatch.undo()
        importlib.reload(main)


@pytest.mark.parametrize("v,ok", [("true", True), ("0", False), ("off", False), (" YES ", True)])
def test_enabled(v, ok):
    assert watchtower.enabled({"UPDOCK_WATCHTOWER_COMPAT": v}) is ok and watchtower.enabled({})
