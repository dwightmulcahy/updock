"""Start / stop / restart / pause / unpause from the UI or API."""
import pytest
from conftest import CID, make_ctr

from app.updater import Updater


@pytest.fixture
def u(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    fake.add(make_ctr())
    return Updater(fake)


def test_actions(u, fake):
    fake.ctrs["web"]["Config"]["Labels"]["updock.stop-timeout"] = "45"
    u.power("web", "stop")
    assert fake.stopped == [CID] and fake.stop_timeout == 45
    u.power("web", "start")
    assert fake.started == [CID] and CID in u.own_starts
    u.power("web", "restart")
    assert fake.restarted == [CID] and fake.restart_timeout == 45
    u.power("web", "pause")
    u.power("web", "unpause")
    assert fake.paused == [CID] and fake.unpaused == [CID]
    assert [e["msg"] for e in u.logs if e["event"] == "power"] == [
        "stopped on request", "started on request", "restarted on request",
        "paused on request", "unpaused on request"]
    with pytest.raises(ValueError):
        u.power("web", "kill")


def test_refuses_protected_and_self(u, fake):
    fake.ctrs["web"]["Config"]["Labels"]["updock.protected"] = "true"
    u.power("web", "stop")
    assert not getattr(fake, "stopped", None) and "protected" in u.state["web"]["message"]
    fake.add(make_ctr(name="updock", cid="u" * 64,
                      Config={**make_ctr()["Config"], "Labels": {"updock.self": "true"}}))
    u.power("updock", "restart")
    assert u.state["updock"]["job"] == "error" and "won't restart its own" in u.state["updock"]["message"]
    u.power("updock", "start")  # starting itself is harmless
    assert fake.started == ["u" * 64]
