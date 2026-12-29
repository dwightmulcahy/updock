"""Home Assistant over MQTT discovery: entities, state, removal, commands."""
import json
import threading
from types import SimpleNamespace

import pytest

from app import homeassistant as ha
from app.homeassistant import HomeAssistant, parse_url, redact, slug


class FakeClient:
    def __init__(self):
        self.sent, self.subs, self.calls = [], [], []

    def username_pw_set(self, u, p):
        self.calls.append(("auth", u, p))

    def tls_set_context(self, ctx):
        self.calls.append(("tls",))

    def will_set(self, topic, payload, qos, retain):
        self.calls.append(("will", topic, payload, retain))

    def reconnect_delay_set(self, a, b):
        pass

    def connect_async(self, host, port, keepalive):
        self.calls.append(("connect", host, port))

    def loop_start(self):
        pass

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, payload, retain))

    def subscribe(self, topic, qos=0):
        self.subs.append(topic)

    def last(self, topic):
        for t, p, _ in reversed(self.sent):
            if t == topic:
                return json.loads(p) if p and p[0] == "{" else p
        raise KeyError(topic)


class FakeUp:
    def __init__(self, rows):
        self.rows, self.run, self.updated, self.ran = rows, None, [], []

    def list(self):
        return [dict(r) for r in self.rows]

    def update(self, name, scheduled=False):
        self.updated.append((name, scheduled))

    def run_all(self, update=True):
        self.ran.append(update)


def row(name, **kw):
    return {"name": name, "image": f"ghcr.io/x/{name}:latest", "image_id": "abc123def456",
            "eligible": True, "current": {"version": "1.0", "id": "abc123def456"}, **kw}


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(ha.threading, "Thread", lambda target, args=(), kwargs=None, daemon=None:
                        SimpleNamespace(start=lambda: target(*args, **(kwargs or {}))))

    def build(rows, **kw):
        client = FakeClient()
        up = FakeUp(rows)
        h = HomeAssistant("mqtts://user:p%40ss@broker.lan", up, version="0.22.0", instance="NAS 1",
                          client_factory=lambda: client, **kw)
        h.client = client
        return h, client, up
    return build


def connect(h, client):
    h._on_connect(client, None, None, SimpleNamespace(is_failure=False))


def test_url_parsing_and_redaction():
    assert parse_url("mqtt://broker") == {"host": "broker", "port": 1883, "tls": False,
                                          "username": None, "password": None}
    assert parse_url("mqtts://u:p%40ss@b:9000")["password"] == "p@ss"
    assert parse_url("mqtts://b")["port"] == 8883
    for bad in ("http://b", "mqtt://", "broker"):
        with pytest.raises(ValueError):
            parse_url(bad)
    assert redact("mqtts://u:secret@b:8883") == "mqtts://•••@b:8883" and redact("mqtt://b") == "mqtt://b"
    assert slug("my web/app") == "my_web_app" and slug("///") == "x"


def test_start_sets_up_the_client(make, monkeypatch):
    h, client, _ = make([])
    started = []
    monkeypatch.setattr(h, "_loop", lambda: started.append(True))
    h.start()
    assert ("auth", "user", "p@ss") in client.calls and ("tls",) in client.calls
    assert ("will", "updock/NAS_1/status", "offline", True) in client.calls
    assert ("connect", "broker.lan", 8883) in client.calls and started
    assert h.status() == {"broker": "mqtts://•••@broker.lan", "connected": False, "error": None,
                          "install": False, "entities": 0}


def test_entities_state_and_summary(make):
    rows = [row("web", update_available=True, latest={"version": "2.0", "changelog": "https://x/r/2.0"}),
            row("db"),
            row("cache", update_available=True, latest={"id": "abc123def456"}, current={"id": "abc123def456"}),
            row("pinned", update_available=True, latest={"version": "3"}, pinned=True),
            row("busy", job="pulling", progress=40)]
    h, c, _ = make(rows, install=True, ui_url="https://updock.lan")
    connect(h, c)
    assert c.last("updock/NAS_1/status") == "online"
    assert set(c.subs) == {"updock/NAS_1/+/install", "updock/NAS_1/check_all", "homeassistant/status"}
    cfg = c.last("homeassistant/update/updock_NAS_1/web/config")
    assert cfg["unique_id"] == "updock_NAS_1_web" and cfg["command_topic"] == "updock/NAS_1/web/install"
    assert cfg["device"]["name"] == "Updock (NAS_1)" and cfg["device"]["configuration_url"] == "https://updock.lan"
    assert cfg["availability_topic"] == "updock/NAS_1/status"
    assert c.last("updock/NAS_1/web/state") == {
        "installed_version": "1.0", "latest_version": "2.0", "title": "ghcr.io/x/web:latest",
        "release_summary": None, "release_url": "https://x/r/2.0", "in_progress": False,
        "update_percentage": None}
    assert c.last("updock/NAS_1/db/state")["latest_version"] == "1.0"  # up to date
    assert c.last("updock/NAS_1/cache/state")["latest_version"] == "abc123def456 (new image)"
    assert "command_topic" not in c.last("homeassistant/update/updock_NAS_1/pinned/config")
    assert c.last("updock/NAS_1/pinned/state")["release_summary"].startswith("Pinned")
    busy = c.last("updock/NAS_1/busy/state")
    assert busy["in_progress"] is True and busy["update_percentage"] == 40
    assert c.last("updock/NAS_1/summary") == {"updates": 2, "containers": 5}  # web + cache
    assert c.last("homeassistant/button/updock_NAS_1/check_all/config")["payload_press"] == "check"
    assert h.status()["entities"] == 5
    assert cfg["default_entity_id"] == "update.updock_NAS_1_web"


def test_only_changes_are_published_and_gone_containers_removed(make):
    h, c, up = make([row("web"), row("db")])
    connect(h, c)
    n = len(c.sent)
    h.sync()
    assert len(c.sent) == n  # nothing changed
    up.rows = [row("web", job="checking")]
    h.sync()
    assert c.last("homeassistant/update/updock_NAS_1/db/config") == ""  # removed
    assert c.last("updock/NAS_1/db/state") == ""
    assert c.last("updock/NAS_1/web/state")["in_progress"] is True
    n = len(c.sent)
    h._on_message(c, None, SimpleNamespace(topic="homeassistant/status", payload=b"offline"))
    assert len(c.sent) == n  # Home Assistant going away changes nothing here
    h._on_message(c, None, SimpleNamespace(topic="homeassistant/status", payload=b"online"))
    assert len([t for t, *_ in c.sent if t == "homeassistant/update/updock_NAS_1/web/config"]) == 2


def test_install_and_check_all_commands(make, caplog):
    rows = [row("web", update_available=True, latest={"version": "2"}), row("pin", pinned=True)]
    h, c, up = make(rows, install=True)
    connect(h, c)
    msg = lambda t, p: SimpleNamespace(topic=t, payload=p)  # noqa: E731
    h._on_message(c, None, msg("updock/NAS_1/web/install", b"install"))
    assert up.updated == [("web", True)]  # with the rules of a scheduled run
    h._on_message(c, None, msg("updock/NAS_1/pin/install", b"install"))
    h._on_message(c, None, msg("updock/NAS_1/ghost/install", b"install"))
    h._on_message(c, None, msg("updock/NAS_1/web/install", b"nope"))
    assert up.updated == [("web", True)]
    assert "install of pin refused" in caplog.text and "unknown container ghost" in caplog.text
    h._on_message(c, None, msg("updock/NAS_1/check_all", b"check"))
    assert up.ran == [False]
    up.run = {"kind": "check"}
    h._on_message(c, None, msg("updock/NAS_1/check_all", b"check"))
    assert up.ran == [False] and "already in progress" in caplog.text


def test_install_off_by_default(make, caplog):
    h, c, up = make([row("web", update_available=True, latest={"version": "2"})])
    connect(h, c)
    assert "command_topic" not in c.last("homeassistant/update/updock_NAS_1/web/config")
    h._on_message(c, None, SimpleNamespace(topic="updock/NAS_1/web/install", payload=b"install"))
    assert up.updated == [] and "UPDOCK_MQTT_INSTALL is off" in caplog.text


def test_refused_connection_and_disconnect(make, caplog):
    h, c, _ = make([row("web")])
    h._on_connect(c, None, None, SimpleNamespace(is_failure=True, __str__=lambda s: "bad"))
    assert not h.connected and "refused" in h.error and c.sent == []
    connect(h, c)
    h._on_disconnect(c, None, None, SimpleNamespace(is_failure=True))
    assert not h.connected and h.error.startswith("disconnected") and "reconnecting" in caplog.text
    h._on_disconnect(c, None, None, SimpleNamespace(is_failure=False))  # a clean stop
    assert h.error.startswith("disconnected")


def test_loop_syncs_when_poked_and_survives_errors(make, monkeypatch, caplog):
    h, c, up = make([row("web")])
    h.connected = True
    rounds = []

    def sync():
        rounds.append(1)
        if len(rounds) == 1:
            h.connected = False  # the next round skips syncing
            raise RuntimeError("docker is down")
        raise SystemExit  # stop the loop
    monkeypatch.setattr(h, "sync", sync)
    monkeypatch.setattr(ha.time, "sleep", lambda s: None)
    monkeypatch.setattr(ha, "SYNC_EVERY", 0)
    h.poke()
    waits = []

    def wait(t):
        waits.append(t)
        if len(waits) == 3:
            h.connected = True
    monkeypatch.setattr(h._wake, "wait", wait)
    with pytest.raises(SystemExit):
        h._loop()
    assert len(rounds) == 2 and len(waits) == 3 and "sync failed: docker is down" in caplog.text


def test_sync_without_a_client_does_nothing(make):
    h, _, _ = make([row("web")])
    h.client = None
    h.sync()
    assert isinstance(h._lock, type(threading.Lock()))


def test_paho_factory():
    h = HomeAssistant("mqtt://b", FakeUp([]))
    client = h._paho()
    assert client.__class__.__name__ == "Client"


def test_from_env(caplog):
    up = FakeUp([])
    assert HomeAssistant.from_env({}, up) is None
    h = HomeAssistant.from_env({"UPDOCK_MQTT_URL": "mqtt://b", "UPDOCK_MQTT_INSTALL": "yes",
                                "UPDOCK_INSTANCE": "nas", "UPDOCK_MQTT_TOPIC": "dock",
                                "UPDOCK_MQTT_DISCOVERY_PREFIX": "ha"}, up, version="1")
    assert (h.base, h.prefix, h.install, h.instance, h.version) == ("dock/nas", "ha", True, "nas", "1")
    plain = HomeAssistant.from_env({"UPDOCK_MQTT_URL": "mqtt://b"}, up)
    assert (plain.base, plain.prefix, plain.install) == ("updock/updock", "homeassistant", False)
    assert HomeAssistant.from_env({"UPDOCK_MQTT_URL": "http://b"}, up) is None
    assert "Home Assistant is off" in caplog.text


def test_start_without_auth_or_tls(make, monkeypatch):
    client = FakeClient()
    h = HomeAssistant("mqtt://broker", FakeUp([]), client_factory=lambda: client)
    monkeypatch.setattr(h, "_loop", lambda: None)
    h.start()
    assert not any(c[0] in ("auth", "tls") for c in client.calls) and ("connect", "broker", 1883) in client.calls
