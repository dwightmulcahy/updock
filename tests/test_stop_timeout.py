"""Per-container stop timeout: label updock.stop-timeout or set in the UI."""
import pytest
from conftest import make_ctr
from test_updater import publish_new

from app.updater import MAX_STOP_TIMEOUT, Updater, parse_stop_timeout


@pytest.fixture
def u(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    fake.add(make_ctr())
    return Updater(fake)


@pytest.mark.parametrize("text,seconds", [("0", 0), ("45", 45), ("90s", 90), ("2m", 120), ("1h", 3600)])
def test_parse_stop_timeout(text, seconds):
    assert parse_stop_timeout(text) == seconds


@pytest.mark.parametrize("text", ["soon", "-5", "61m", "2h"])
def test_parse_stop_timeout_rejects(text):
    with pytest.raises(ValueError):
        parse_stop_timeout(text)


def test_label_ui_container_and_default(u, fake):
    ctr = fake.inspect("web")
    labels = fake.ctrs["web"]["Config"]["Labels"]
    assert u.stop_timeout_info("web", labels) is None and u.stop_timeout(ctr) == 10
    fake.ctrs["web"]["Config"]["StopTimeout"] = 0  # the container's own value, even 0
    assert u.stop_timeout(fake.inspect("web")) == 0
    labels["updock.stop-timeout"] = " 90s "
    assert u.stop_timeout_info("web", labels) == {"seconds": 90, "source": "label"}
    assert u.stop_timeout(fake.inspect("web")) == 90
    assert u.set_stop_timeout("web", "5m") == {"seconds": 300, "source": "gui"}
    assert u.logs[-1]["msg"] == "stop timeout set to 300s" and u.stop_timeout(fake.inspect("web")) == 300
    assert {r["name"]: r for r in u.list()}["web"]["stop_timeout"] == {"seconds": 300, "source": "gui"}
    assert u.set_stop_timeout("web", "") == {"seconds": 90, "source": "label"}
    assert u.logs[-1]["msg"] == "stop timeout cleared"
    with pytest.raises(ValueError):
        u.set_stop_timeout("web", f"{MAX_STOP_TIMEOUT + 1}")
    labels["updock.stop-timeout"] = "forever"
    assert u.stop_timeout_info("web", labels) is None
    assert u.stop_timeout_info("web", labels) is None
    bad = [e["msg"] for e in u.logs if "invalid updock.stop-timeout='forever'" in e["msg"]]
    assert len(bad) == 1 and bad[0].endswith("; using the container's own stop timeout")


def test_update_and_delete_use_it(u, fake):
    fake.ctrs["web"]["Config"]["Labels"]["updock.stop-timeout"] = "75"
    publish_new(fake)
    u.update("web")
    assert u.state["web"]["job"] == "updated" and fake.stop_timeout == 75
    u.set_stop_timeout("web", "20")
    u.delete("web")
    assert fake.stop_timeout == 20


def test_global_default_under_the_container_own(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    fake.add(make_ctr())
    u = Updater(fake, stop_timeout=45)
    assert u.stop_timeout(fake.inspect("web")) == 45  # UPDOCK_STOP_TIMEOUT
    fake.ctrs["web"]["Config"]["StopTimeout"] = 5  # stop_grace_period wins over it
    assert u.stop_timeout(fake.inspect("web")) == 5
    fake.ctrs["web"]["Config"]["Labels"]["updock.stop-timeout"] = "2m"
    assert u.stop_timeout(fake.inspect("web")) == 120


def test_setting(monkeypatch, caplog):
    from app import main
    monkeypatch.delenv("UPDOCK_STOP_TIMEOUT", raising=False)
    assert main._stop_timeout_setting() is None
    monkeypatch.setenv("UPDOCK_STOP_TIMEOUT", " 2m ")
    assert main._stop_timeout_setting() == 120
    monkeypatch.setenv("UPDOCK_STOP_TIMEOUT", "forever")
    with pytest.raises(SystemExit) as e:
        main._stop_timeout_setting()
    assert e.value.code == 2 and "UPDOCK_STOP_TIMEOUT='forever'" in caplog.text
