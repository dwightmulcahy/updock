"""Home Assistant integration over MQTT discovery (UPDOCK_MQTT_URL).

Each container becomes a native Home Assistant `update` entity under one device for this
Updock: installed and latest version, release notes link, live pull progress. Updock also
publishes a "updates available" sensor and a "Check all" button. Install (from Home
Assistant or an automation) is only offered when UPDOCK_MQTT_INSTALL=true, never for
pinned, monitor-only or protected containers, and runs with the rules of a scheduled run
(cooldown, version policy, approval).

Topics (with UPDOCK_MQTT_TOPIC=updock):
  updock/<instance>/status                  online / offline (retained, last will)
  updock/<instance>/<container>/state       JSON for the update entity (retained)
  updock/<instance>/<container>/install     command: "install"
  updock/<instance>/summary                 {"updates": N} (retained)
  updock/<instance>/check_all               command: "check"
  <discovery prefix>/<component>/<node>/<object>/config   discovery (retained)
"""
import json
import logging
import re
import ssl
import threading
import time
from urllib.parse import unquote, urlsplit

log = logging.getLogger("updock")

BUSY = {"pulling", "updating", "checking"}
SYNC_EVERY = 5  # seconds between state comparisons; only changes are published
SUMMARY_MAX = 255  # Home Assistant's limit for release_summary


def slug(text):
    """A topic / object-id safe form of a container or instance name."""
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_") or "x"


def parse_url(url):
    """mqtt[s]://[user[:password]@]host[:port] -> dict for the client (port 1883 / 8883)."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("mqtt", "mqtts") or not parts.hostname:
        raise ValueError("use mqtt://host[:1883] or mqtts://user:password@host[:8883]")
    tls = parts.scheme == "mqtts"
    return {"host": parts.hostname, "port": parts.port or (8883 if tls else 1883), "tls": tls,
            "username": unquote(parts.username) if parts.username else None,
            "password": unquote(parts.password) if parts.password else None}


def redact(url):
    parts = urlsplit(url.strip())
    return f"{parts.scheme}://{'•••@' if parts.username else ''}{parts.hostname}" + \
        (f":{parts.port}" if parts.port else "")


def version_of(info, fallback=""):
    """The version Home Assistant shows: the version label, else the short image id."""
    info = info or {}
    return str(info.get("version") or info.get("id") or fallback)


class HomeAssistant:
    """Keeps Home Assistant in step with Updock's containers. `client_factory` builds a
    paho-mqtt Client (swapped in tests); `install` allows the Install button."""

    def __init__(self, url, updater, version="dev", instance="updock", topic="updock",
                 prefix="homeassistant", install=False, ui_url="", client_factory=None):
        self.cfg = parse_url(url)
        self.url_redacted = redact(url)
        self.up, self.version, self.install = updater, version, install
        self.instance = slug(instance)
        self.base = f"{topic.strip('/')}/{self.instance}"
        self.prefix = prefix.strip("/")
        self.ui_url = ui_url
        self.node = f"updock_{self.instance}"
        self.connected = False
        self.error = None
        self._published = {}  # topic -> payload last sent (only changes go out)
        self._entities = set()  # container slugs with a discovery config
        self._names = {}  # slug -> container name, for commands
        self._lock = threading.Lock()
        self._factory = client_factory or self._paho
        self._wake = threading.Event()
        self.client = None

    @classmethod
    def from_env(cls, env, updater, version="dev"):
        """The integration configured by UPDOCK_MQTT_* (None when UPDOCK_MQTT_URL is unset or
        invalid; an invalid one is logged)."""
        url = (env.get("UPDOCK_MQTT_URL") or "").strip()
        if not url:
            return None
        flag = (env.get("UPDOCK_MQTT_INSTALL") or "").strip().lower() in {"1", "true", "yes", "on"}
        try:
            return cls(url, updater, version=version,
                       instance=(env.get("UPDOCK_INSTANCE") or "").strip() or "updock",
                       topic=(env.get("UPDOCK_MQTT_TOPIC") or "").strip() or "updock",
                       prefix=(env.get("UPDOCK_MQTT_DISCOVERY_PREFIX") or "").strip() or "homeassistant",
                       install=flag, ui_url=env.get("UPDOCK_URL", ""))
        except ValueError as e:
            log.error("UPDOCK_MQTT_URL: %s; Home Assistant is off", e, extra={"event": "mqtt"})
            return None

    # ---- connection ----
    def _paho(self):
        import paho.mqtt.client as mqtt
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{self.node}")

    def start(self):
        c = self.client = self._factory()
        if self.cfg["username"]:
            c.username_pw_set(self.cfg["username"], self.cfg["password"])
        if self.cfg["tls"]:
            c.tls_set_context(ssl.create_default_context())
        c.will_set(f"{self.base}/status", "offline", qos=1, retain=True)
        c.on_connect, c.on_disconnect, c.on_message = self._on_connect, self._on_disconnect, \
            self._on_message
        c.reconnect_delay_set(1, 60)
        c.connect_async(self.cfg["host"], self.cfg["port"], keepalive=60)
        c.loop_start()
        threading.Thread(target=self._loop, daemon=True).start()
        log.info("home assistant: MQTT %s, discovery prefix %s%s", self.url_redacted,
                 self.prefix, ", install allowed" if self.install else "",
                 extra={"event": "mqtt"})

    def _on_connect(self, client, userdata, flags, reason, properties=None):
        if getattr(reason, "is_failure", False):
            self.connected, self.error = False, f"broker refused the connection: {reason}"
            log.warning("home assistant: %s", self.error, extra={"event": "mqtt"})
            return
        self.connected, self.error = True, None
        with self._lock:
            self._published.clear()  # the broker may have lost retained messages
            self._entities.clear()
        client.publish(f"{self.base}/status", "online", qos=1, retain=True)
        client.subscribe(f"{self.base}/+/install", qos=1)
        client.subscribe(f"{self.base}/check_all", qos=1)
        client.subscribe(f"{self.prefix}/status", qos=1)  # Home Assistant restarted
        log.info("home assistant: connected to %s", self.url_redacted, extra={"event": "mqtt"})
        threading.Thread(target=self.sync, daemon=True).start()  # not in the network thread

    def _on_disconnect(self, client, userdata, flags, reason=None, properties=None):
        self.connected = False
        if getattr(reason, "is_failure", False):
            self.error = f"disconnected: {reason}"
            log.warning("home assistant: %s; reconnecting", self.error, extra={"event": "mqtt"})

    def poke(self):
        """Something changed (a check, an update's progress): publish soon."""
        self._wake.set()

    def _loop(self):
        while True:
            self._wake.wait(SYNC_EVERY)
            if self._wake.is_set():
                self._wake.clear()
                time.sleep(0.5)  # gather a burst of changes into one round
            try:
                if self.connected:
                    self.sync()
            except Exception as e:  # keep going: the next round may work
                log.warning("home assistant: sync failed: %s", e, extra={"event": "mqtt"})

    def status(self):
        return {"broker": self.url_redacted, "connected": self.connected, "error": self.error,
                "install": self.install, "entities": len(self._entities)}

    # ---- publishing ----
    def _send(self, topic, payload, force=False):
        text = payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True)
        if not force and self._published.get(topic) == text:
            return
        self._published[topic] = text
        self.client.publish(topic, text, qos=1, retain=True)

    def device(self):
        d = {"identifiers": [self.node], "name": f"Updock ({self.instance})",
             "manufacturer": "Updock", "model": "Docker container updater",
             "sw_version": self.version}
        if self.ui_url:
            d["configuration_url"] = self.ui_url
        return d

    def _availability(self):
        return {"availability_topic": f"{self.base}/status"}

    def installable(self, row):
        return self.install and row.get("eligible") and not row.get("pinned") \
            and not row.get("monitor_only") and not row.get("protected")

    def entity_config(self, row):
        s = slug(row["name"])
        cfg = {"name": row["name"], "unique_id": f"{self.node}_{s}",
               "default_entity_id": f"update.updock_{self.instance}_{s}",
               "state_topic": f"{self.base}/{s}/state", "device": self.device(),
               "entity_category": "diagnostic" if not row.get("eligible") else None,
               **self._availability()}
        if self.installable(row):
            cfg.update(command_topic=f"{self.base}/{s}/install", payload_install="install")
        return {k: v for k, v in cfg.items() if v is not None}

    def entity_state(self, row):
        cur = version_of(row.get("current"), row.get("image_id", ""))
        new = cur
        if row.get("update_available"):
            new = version_of(row.get("latest"), "newer image")
            if new == cur:  # same label, new digest (e.g. a rebuilt :latest)
                new = f"{cur} (new image)"
        latest = row.get("latest") or {}
        notes = latest.get("changelog") if row.get("update_available") else \
            (row.get("current") or {}).get("changelog")
        why = row.get("message") or ""
        if row.get("update_available") and (row.get("pinned") or row.get("monitor_only")):
            why = "Pinned: Updock won't apply this update on its own."
        busy = row.get("job") in BUSY
        st = {"installed_version": cur, "latest_version": new, "title": row["image"],
              "release_summary": why[:SUMMARY_MAX] or None, "release_url": notes or None,
              "in_progress": busy,
              "update_percentage": row.get("progress") if busy and row.get("progress") is not None
              else None}
        return st

    def sync(self):
        """Publish discovery for new containers, state for changed ones, and remove the
        entities of containers that are gone."""
        if not self.client:
            return
        with self._lock:
            rows = [r for r in self.up.list() if not r["name"].endswith("-updock-old")]
            seen = set()
            for row in rows:
                s = slug(row["name"])
                seen.add(s)
                self._names[s] = row["name"]
                self._send(f"{self.prefix}/update/{self.node}/{s}/config", self.entity_config(row))
                self._send(f"{self.base}/{s}/state", self.entity_state(row))
            for s in self._entities - seen:  # removed: an empty retained config deletes it
                self._send(f"{self.prefix}/update/{self.node}/{s}/config", "")
                self._send(f"{self.base}/{s}/state", "")
                self._names.pop(s, None)
            self._entities = seen
            self._summary(rows)

    def _summary(self, rows):
        ups = sum(1 for r in rows if r.get("update_available") and r.get("eligible")
                  and not r.get("pinned") and not r.get("monitor_only"))
        self._send(f"{self.prefix}/sensor/{self.node}/updates/config", {
            "name": "Updates available", "unique_id": f"{self.node}_updates",
            "default_entity_id": f"sensor.updock_{self.instance}_updates", "state_topic": f"{self.base}/summary",
            "value_template": "{{ value_json.updates }}", "icon": "mdi:package-up",
            "state_class": "measurement", "device": self.device(), **self._availability()})
        self._send(f"{self.base}/summary", {"updates": ups, "containers": len(rows)})
        self._send(f"{self.prefix}/button/{self.node}/check_all/config", {
            "name": "Check all", "unique_id": f"{self.node}_check_all",
            "default_entity_id": f"button.updock_{self.instance}_check_all",
            "command_topic": f"{self.base}/check_all", "payload_press": "check",
            "icon": "mdi:refresh", "device": self.device(), **self._availability()})

    # ---- commands ----
    def _on_message(self, client, userdata, msg):
        topic, payload = msg.topic, msg.payload.decode(errors="replace").strip()
        if topic == f"{self.prefix}/status":
            if payload == "online":  # Home Assistant restarted: send everything again
                with self._lock:
                    self._published.clear()
                threading.Thread(target=self.sync, daemon=True).start()
            return
        if topic == f"{self.base}/check_all" and payload == "check":
            log.info("home assistant: Check all pressed", extra={"event": "mqtt"})
            threading.Thread(target=self._check_all, daemon=True).start()
            return
        m = re.fullmatch(re.escape(self.base) + r"/([^/]+)/install", topic)
        if m and payload == "install":
            self._install(m[1])

    def _check_all(self):
        if self.up.run:
            log.info("home assistant: a run is already in progress", extra={"event": "mqtt"})
            return
        self.up.run_all(update=False)

    def _install(self, s):
        name = self._names.get(s)
        row = next((r for r in self.up.list() if r["name"] == name), None) if name else None
        if not row:
            log.warning("home assistant: install for unknown container %s", s, extra={"event": "mqtt"})
            return
        if not self.installable(row):
            log.warning("home assistant: install of %s refused (%s)", name,
                        "UPDOCK_MQTT_INSTALL is off" if not self.install else
                        "pinned, monitor-only, protected or excluded", extra={"event": "mqtt"})
            return
        log.info("home assistant: install of %s requested", name, extra={"event": "mqtt"})
        # the rules of a scheduled run: cooldown, version policy and approval still apply
        threading.Thread(target=self.up.update, args=(name,), kwargs={"scheduled": True},
                         daemon=True).start()
