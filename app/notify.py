"""Notifications: email (EmailNotifier) and notification URLs (channels.py), combined by
Notifier. Events raised during a scheduled run are batched into one message per target."""
import logging
import smtplib
import socket
import ssl
import threading
import time
from collections import Counter
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import httpx

from .channels import ChannelError, parse, severity, split_urls
from .email_render import html_body, text_body, title
from .message import headline, render, unknown_placeholders

log = logging.getLogger("updock")

ALL_EVENTS = ("update", "rollback", "error", "available", "approval", "deploy", "disk", "delete",
              "unhealthy", "healthy", "self-update")
DEFAULT_EVENTS = ("update", "rollback", "error", "available", "approval", "disk", "unhealthy",
                  "healthy", "self-update")


class EmailNotifier:
    def __init__(self, host="", port=587, user="", password="", sender="", to=(),
                 security="starttls", events=DEFAULT_EVENTS, instance=None, url="",
                 timeout=20, smtp=smtplib.SMTP, smtp_ssl=smtplib.SMTP_SSL, version=None,
                 subject=None):
        self.host, self.port, self.user, self.password = host, int(port), user, password
        self.to = [t.strip() for t in to if t.strip()]
        self.sender = sender or user or f"updock@{socket.gethostname()}"
        self.security = (security or "starttls").lower()
        self.events = {e.strip() for e in events if e.strip()}
        self.instance = instance or socket.gethostname()
        self.url = url
        self.timeout = timeout
        self.version = version
        self.subject = subject  # UPDOCK_NOTIFY_TITLE: replaces "[updock] <headline>"
        self._smtp, self._smtp_ssl = smtp, smtp_ssl
        self._local = threading.local()

    @classmethod
    def from_env(cls, env, version=None):
        split = lambda v: [x for x in (v or "").split(",") if x.strip()]
        return cls(host=env.get("UPDOCK_SMTP_HOST", ""), port=env.get("UPDOCK_SMTP_PORT", "587"),
                   user=env.get("UPDOCK_SMTP_USER", ""), password=env.get("UPDOCK_SMTP_PASSWORD", ""),
                   sender=env.get("UPDOCK_SMTP_FROM", ""), to=split(env.get("UPDOCK_SMTP_TO")),
                   security=env.get("UPDOCK_SMTP_SECURITY", "starttls"),
                   events=split(env.get("UPDOCK_NOTIFY_EVENTS")) or DEFAULT_EVENTS,
                   instance=env.get("UPDOCK_INSTANCE") or None, url=env.get("UPDOCK_URL", ""),
                   version=version, subject=env.get("UPDOCK_NOTIFY_TITLE") or None)

    @property
    def enabled(self):
        return bool(self.host and self.to)

    def describe(self):
        return {"enabled": self.enabled, "to": self.to, "events": sorted(self.events),
                "server": f"{self.host}:{self.port}" if self.host else None}

    def notify(self, event, container, message, details=None):
        """`details`: optional structured info shown in the email (see email_render.rows)."""
        if not self.enabled or event not in self.events:
            return
        item = {"t": time.time(), "event": event, "container": container, "msg": message,
                "details": details or {}}
        batch = getattr(self._local, "batch", None)
        if batch is not None:
            batch.append(item)
        else:
            self.send([item])

    @contextmanager
    def batch(self):
        """Collect notifications raised in this thread and send them as one email."""
        outer = getattr(self._local, "batch", None)
        if outer is not None:  # nested: the outer batch sends
            yield
            return
        self._local.batch = items = []
        try:
            yield
        finally:
            self._local.batch = None
            if items:
                self.send(items)

    def compose(self, items):
        head = headline(items, self.instance, title)
        subject = render(items, self.instance, self.url, "text",
                         {"title": self.subject})[0] if self.subject else f"[updock] {head}"
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, self.sender, ", ".join(self.to)
        msg["Date"], msg["Message-ID"] = formatdate(localtime=True), make_msgid(domain="updock")
        msg.set_content(text_body(items, self.instance, self.url, self.version))
        msg.add_alternative(html_body(items, self.instance, self.url, self.version), subtype="html")
        return msg

    def _deliver(self, msg):
        ctx = ssl.create_default_context()
        if self.security == "ssl":
            server = self._smtp_ssl(self.host, self.port, timeout=self.timeout, context=ctx)
        else:
            server = self._smtp(self.host, self.port, timeout=self.timeout)
        with server:
            if self.security == "starttls":
                server.starttls(context=ctx)
            if self.user:
                server.login(self.user, self.password)
            server.send_message(msg)

    def send(self, items, raise_errors=False):
        msg = self.compose(items)
        try:
            self._deliver(msg)
        except Exception as e:
            log.error("email to %s failed: %s", ", ".join(self.to), e, extra={"event": "notify"})
            if raise_errors:
                raise
            return False
        log.info("emailed %s: %s", ", ".join(self.to), msg["Subject"], extra={"event": "notify"})
        return True

    def test(self):
        if not self.enabled:
            raise RuntimeError("email is not configured (set UPDOCK_SMTP_HOST and UPDOCK_SMTP_TO)")
        self.send([{"t": time.time(), "event": "test", "container": None,
                    "msg": "Test email from Updock. Notifications are working."}],
                  raise_errors=True)


TEST_ITEM = {"event": "test", "container": None,
             "msg": "Test notification from Updock. Notifications are working."}


class Notifier:
    """Email plus the notification URLs. Each target gets the events it asked for: email
    and URLs without `?events=` use UPDOCK_NOTIFY_EVENTS. Sending happens in a background
    thread (`threaded=False` in tests), so a slow service never holds up an update."""

    def __init__(self, email, channels=(), invalid=0, client=None, threaded=True, templates=None):
        self.email, self.channels, self.invalid = email, list(channels), invalid
        self.templates = templates or {}  # UPDOCK_NOTIFY_TITLE / _BODY / _LINE
        self.client = client or httpx.Client(timeout=10, follow_redirects=False)
        self.threaded = threaded
        self.counts = Counter()  # (target, "ok" | "failed") -> n
        self._local = threading.local()

    @classmethod
    def from_env(cls, env, version=None, **kw):
        email = EmailNotifier.from_env(env, version=version)
        channels, invalid = [], 0
        for n, url in enumerate(split_urls(env.get("UPDOCK_NOTIFY_URLS")), 1):
            try:
                channels.append(parse(url))
            except ChannelError as e:
                invalid += 1
                log.error("notification URL #%d ignored: %s", n, e, extra={"event": "notify"})
        templates = {k: env[f"UPDOCK_NOTIFY_{k.upper()}"] for k in ("title", "body", "line")
                     if (env.get(f"UPDOCK_NOTIFY_{k.upper()}") or "").strip()}
        for where, tpl in [("UPDOCK_NOTIFY_*", templates)] + [
                (f"notification URL {c.redacted}", c.templates) for c in channels]:
            for kind, text in tpl.items():
                bad = unknown_placeholders(text, kind)
                if bad:
                    log.warning("%s %s template: unknown placeholder(s) %s (left empty)", where, kind,
                                ", ".join("{{" + b + "}}" for b in bad), extra={"event": "notify"})
        return cls(email, channels, invalid, templates=templates, **kw)

    # what main.py and the UI read
    @property
    def enabled(self):
        return self.email.enabled or bool(self.channels)

    @property
    def to(self):
        return self.email.to

    @property
    def events(self):
        return self.email.events

    def describe(self):
        return {**self.email.describe(), "enabled": self.enabled, "email": self.email.enabled,
                "channels": [{"service": c.service, "target": c.redacted,
                              "events": sorted(c.events) if c.events is not None else None}
                             for c in self.channels],
                "invalid": self.invalid}

    def _email_wants(self, event):
        return self.email.enabled and (event in self.email.events or event == "test")

    def _channel_wants(self, ch, event):
        return event == "test" or ch.wants(event, self.email.events)

    def wants(self, event):
        return self._email_wants(event) or any(self._channel_wants(c, event) for c in self.channels)

    def notify(self, event, container, message, details=None):
        if not self.wants(event):
            return
        item = {"t": time.time(), "event": event, "container": container, "msg": message,
                "details": details or {}}
        batch = getattr(self._local, "batch", None)
        if batch is not None:
            batch.append(item)
        else:
            self.dispatch([item])

    @contextmanager
    def batch(self):
        """Collect notifications raised in this thread and send them as one message each."""
        if getattr(self._local, "batch", None) is not None:
            yield
            return
        self._local.batch = items = []
        try:
            yield
        finally:
            self._local.batch = None
            if items:
                self.dispatch(items)

    def dispatch(self, items):
        if self.threaded:
            threading.Thread(target=self.send_all, args=(items,), daemon=True).start()
        else:
            self.send_all(items)

    def send_all(self, items):
        """Send to every target that wants some of the items; returns
        [{"target", "ok", "error"}] (errors are logged, never raised)."""
        results = []
        mine = [i for i in items if self._email_wants(i["event"])]
        if mine:
            try:
                self.email.send(mine, raise_errors=True)
                results.append({"target": "email", "ok": True, "error": None})
            except Exception as e:
                results.append({"target": "email", "ok": False, "error": str(e)})
            self.counts["email", "ok" if results[-1]["ok"] else "failed"] += 1
        inst, url = self.email.instance, self.email.url
        for ch in self.channels:
            mine = [i for i in items if self._channel_wants(ch, i["event"])]
            if not mine:
                continue
            title, body = render(mine, inst, url, ch.markup, {**self.templates, **ch.templates})
            try:
                ch.send(self.client, title, body, severity(mine), mine,
                        {"instance": inst, "url": url})
                log.info("notified %s: %s", ch.redacted, title, extra={"event": "notify"})
                results.append({"target": ch.redacted, "ok": True, "error": None})
            except Exception as e:
                err = ch.scrub(e)
                log.error("notification to %s failed: %s", ch.redacted, err, extra={"event": "notify"})
                results.append({"target": ch.redacted, "ok": False, "error": err})
            self.counts[ch.service, "ok" if results[-1]["ok"] else "failed"] += 1
        return results

    def test(self):
        """Send a test to every target, synchronously. Returns the results."""
        if not self.enabled:
            raise RuntimeError("no notifications are configured: set UPDOCK_SMTP_HOST and "
                               "UPDOCK_SMTP_TO, or UPDOCK_NOTIFY_URLS")
        return self.send_all([{**TEST_ITEM, "t": time.time(), "details": {}}])
