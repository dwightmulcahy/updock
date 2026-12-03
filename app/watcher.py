"""Check containers as soon as they start.

Follows Docker's event stream for container starts (the socket proxy allows /events by
default). A container is checked when Updock hasn't seen that container ID yet: a new
container, or one recreated by `docker compose up`. Plain restarts and Updock's own
recreates are left alone. If the stream isn't available, a light poll of the container
list every POLL seconds does the same job, so nothing depends on it."""
import logging
import threading

log = logging.getLogger("updock")
POLL = 60
SKIP_SUFFIXES = ("-updock-old", "-updock-helper")


class StartWatcher:
    def __init__(self, up, enabled=True):
        self.up, self.enabled = up, enabled
        self.known = {}                 # name -> container ID last seen running
        self.stop = threading.Event()
        self.mode = None                # "events" or "poll", for /about
        self._warned = False

    def snapshot(self):
        """Remember what is running now; those are not new."""
        self.known = {c["Names"][0].lstrip("/"): c["Id"] for c in self.up.d.containers()}

    def scan(self):
        """Check every running container whose ID is new (catch-up / poll fallback)."""
        for c in self.up.d.containers():
            self.started(c["Names"][0].lstrip("/"), c["Id"], c)

    def started(self, name, cid, entry=None):
        if not name or self.known.get(name) == cid or name.endswith(SKIP_SUFFIXES):
            return False
        self.known[name] = cid
        up = self.up
        if cid in up.own_starts:
            up.own_starts.discard(cid)
            return False  # Updock created or restarted it itself (an update, rollback, revive)
        if up.locks[name].locked() or name in up.queue:
            return False  # Updock is working on it (its own recreate, or a run)
        entry = entry or next((c for c in up.d.containers()
                               if c["Names"][0].lstrip("/") == name), None)
        if entry is None or not up.eligible(entry):
            return False
        up._log("started: checking for a newer image", container=name, event="check")
        up.background_check(name)
        return True

    def follow(self):
        """Handle start events until the stream ends or fails."""
        for ev in self.up.d.events({"type": ["container"], "event": ["start"]}):
            self.mode = "events"
            attrs = (ev.get("Actor") or {}).get("Attributes") or {}
            self.started(attrs.get("name", ""), ev.get("id") or (ev.get("Actor") or {}).get("ID"))

    def run(self):
        if not self.enabled:
            return
        try:
            self.snapshot()
        except Exception as e:
            log.warning("start watcher: can't list containers: %s", e, extra={"event": "check"})
        while not self.stop.is_set():
            try:
                self.follow()
            except Exception as e:
                self.mode = "poll"
                if not self._warned:
                    self._warned = True
                    log.info("start watcher: Docker events unavailable (%s); polling every %ss",
                             e, POLL, extra={"event": "check"})
            if self.stop.wait(POLL if self.mode == "poll" else 5):
                return
            try:
                self.scan()  # catch up on anything started while not following
            except Exception as e:
                log.warning("start watcher: %s", e, extra={"event": "check"})
