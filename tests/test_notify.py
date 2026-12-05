import logging
import smtplib

import pytest

from app.notify import DEFAULT_EVENTS, EmailNotifier


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls, self.sent = [], []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.calls.append("quit")

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, u, p):
        self.calls.append(("login", u, p))

    def send_message(self, msg):
        if getattr(FakeSMTP, "fail", None):
            raise FakeSMTP.fail
        self.sent.append(msg)


@pytest.fixture(autouse=True)
def reset():
    FakeSMTP.instances, FakeSMTP.fail = [], None


def mk(**kw):
    base = dict(host="smtp.example.com", to=["a@x.io", " b@x.io ", ""], user="u", password="p",
                instance="nas", smtp=FakeSMTP, smtp_ssl=FakeSMTP)
    return EmailNotifier(**{**base, **kw})


def test_disabled_without_host_or_recipients():
    n = EmailNotifier(smtp=FakeSMTP)
    assert not n.enabled and n.describe() == {"enabled": False, "to": [], "events": sorted(DEFAULT_EVENTS),
                                              "server": None}
    n.notify("update", "web", "x")
    with n.batch():
        n.notify("update", "web", "x")
    assert FakeSMTP.instances == []
    with pytest.raises(RuntimeError, match="not configured"):
        n.test()


def test_single_event_email_starttls_login():
    n = mk(url="http://nas:8080")
    n.notify("update", "web", "test/app 1 -> 2")
    s = FakeSMTP.instances[0]
    assert (s.host, s.port, s.timeout) == ("smtp.example.com", 587, 20)
    assert s.calls == ["starttls", ("login", "u", "p"), "quit"]
    msg = s.sent[0]
    assert msg["Subject"] == "[updock] web: updated"
    assert msg["To"] == "a@x.io, b@x.io" and msg["From"] == "u"
    body = msg.get_body(("plain",)).get_content()
    assert "Updock on nas" in body and "[updated]  web: test/app 1 -> 2" in body
    assert "Open Updock: http://nas:8080" in body


def test_event_filter():
    n = mk(events=["rollback"])
    n.notify("update", "web", "x")
    assert FakeSMTP.instances == []
    n.notify("rollback", "web", "x")
    assert len(FakeSMTP.instances) == 1


def test_ssl_and_no_auth():
    n = mk(security="SSL", user="", port="465", sender="ops@x.io")
    n.notify("error", "web", "boom")
    s = FakeSMTP.instances[0]
    assert s.port == 465 and s.context is not None and s.calls == ["quit"]
    assert s.sent[0]["From"] == "ops@x.io"


def test_plain_smtp_no_tls():
    n = mk(security="none", user="")
    n.notify("error", None, "boom")
    assert FakeSMTP.instances[0].calls == ["quit"]
    assert FakeSMTP.instances[0].sent[0]["Subject"] == "[updock] nas: failed"


def test_batch_combines_and_nesting():
    n = mk()
    with n.batch():
        n.notify("update", "web", "a")
        with n.batch():
            n.notify("update", "db", "b")
        n.notify("rollback", "app", "c")
        assert FakeSMTP.instances == []
    assert len(FakeSMTP.instances) == 1
    msg = FakeSMTP.instances[0].sent[0]
    assert msg["Subject"] == "[updock] nas: 1 rolled back, 2 updated"
    body = msg.get_body(("plain",)).get_content()
    assert body.index("web: a") < body.index("db: b") < body.index("app: c")


def test_empty_batch_sends_nothing():
    n = mk()
    with n.batch():
        pass
    assert FakeSMTP.instances == []


def test_send_failure_logged_not_raised(caplog):
    FakeSMTP.fail = smtplib.SMTPAuthenticationError(535, b"bad creds")
    n = mk()
    with caplog.at_level(logging.ERROR, logger="updock"):
        n.notify("update", "web", "x")
    rec = caplog.records[-1]
    assert "email to a@x.io, b@x.io failed" in rec.getMessage() and rec.event == "notify"


def test_success_logged(caplog):
    with caplog.at_level(logging.INFO, logger="updock"):
        mk().notify("update", "web", "x")
    assert caplog.records[-1].getMessage() == "emailed a@x.io, b@x.io: [updock] web: updated"


def test_test_email_raises_on_failure():
    FakeSMTP.fail = OSError("connection refused")
    with pytest.raises(OSError):
        mk().test()
    FakeSMTP.fail = None
    mk().test()
    m = FakeSMTP.instances[-1].sent[0]
    assert "Test email from Updock" in m.get_body(("plain",)).get_content()
    assert m["Subject"] == "[updock] nas: test email"
    assert m["Date"] and m["Message-ID"].endswith("@updock>")


def test_from_env_defaults_and_values():
    n = EmailNotifier.from_env({})
    assert not n.enabled and n.port == 587 and n.security == "starttls"
    assert n.events == set(DEFAULT_EVENTS) and n.sender.startswith("updock@")
    n = EmailNotifier.from_env({"UPDOCK_SMTP_HOST": "h", "UPDOCK_SMTP_PORT": "2525",
                                "UPDOCK_SMTP_TO": "a@x, b@x", "UPDOCK_NOTIFY_EVENTS": "update,deploy",
                                "UPDOCK_SMTP_SECURITY": "ssl", "UPDOCK_INSTANCE": "box",
                                "UPDOCK_URL": "http://box"})
    assert n.enabled and n.to == ["a@x", "b@x"] and n.events == {"update", "deploy"}
    assert n.describe() == {"enabled": True, "to": ["a@x", "b@x"], "events": ["deploy", "update"],
                            "server": "h:2525"}
    assert n.instance == "box" and n.url == "http://box"


def test_default_factories_are_smtplib():
    n = EmailNotifier()
    assert n._smtp is smtplib.SMTP and n._smtp_ssl is smtplib.SMTP_SSL


# ---------- Notifier: email + notification URLs ----------

import json  # noqa: E402

import httpx  # noqa: E402

from app import notify  # noqa: E402
from app.notify import Notifier  # noqa: E402


def mails():
    return [m for i in FakeSMTP.instances for m in i.sent]


def make_notifier(urls="", smtp=False, events=None, transport=None, threaded=False, **extra):
    env = {"UPDOCK_NOTIFY_URLS": urls, "UPDOCK_INSTANCE": "nas", "UPDOCK_URL": "https://u.lan", **extra}
    if smtp:
        env.update(UPDOCK_SMTP_HOST="smtp", UPDOCK_SMTP_TO="a@x.io")
    if events:
        env["UPDOCK_NOTIFY_EVENTS"] = events
    seen = []

    def handler(req):
        seen.append(req)
        return (transport or (lambda r: httpx.Response(200)))(req)
    n = Notifier.from_env(env, client=httpx.Client(transport=httpx.MockTransport(handler)),
                          threaded=threaded)
    n.email._smtp = FakeSMTP
    return n, seen


def test_notifier_from_env_and_describe(caplog):
    n, _ = make_notifier("ntfy://a, bogus://x discord://1/t?events=error", smtp=True)
    assert n.enabled and n.to == ["a@x.io"] and n.invalid == 1 and len(n.channels) == 2
    assert "notification URL #2 ignored" in caplog.text and "bogus" in caplog.text
    d = n.describe()
    assert d["email"] and d["channels"] == [
        {"service": "ntfy", "target": "ntfy://ntfy.sh/a", "events": None},
        {"service": "discord", "target": "discord://1/•••", "events": ["error"]}]
    assert d["invalid"] == 1 and n.events == set(DEFAULT_EVENTS)
    off, _ = make_notifier()
    assert not off.enabled and not off.wants("update")
    with pytest.raises(RuntimeError, match="no notifications are configured"):
        off.test()


def test_notifier_routes_events_per_target():
    FakeSMTP.instances.clear()
    n, seen = make_notifier("ntfy://all discord://1/t?events=rollback", smtp=True, events="update,rollback")
    n.notify("deploy", "web", "deployed")         # nobody wants it
    assert seen == [] and mails() == []
    n.notify("update", "web", "updated", {"to": {"version": "2"}})
    assert [str(r.url) for r in seen] == ["https://ntfy.sh/"] and len(mails()) == 1
    assert mails()[-1]["Subject"] == "[updock] web: updated to 2"
    n.notify("rollback", "db", "rolled back")
    assert len(seen) == 3 and "discord.com" in str(seen[2].url)
    assert n.counts == {("email", "ok"): 2, ("ntfy", "ok"): 2, ("discord", "ok"): 1}


def test_notifier_batches_one_message_per_target():
    n, seen = make_notifier("ntfy://a")
    with n.batch():
        n.notify("update", "web", "updated")
        with n.batch():
            n.notify("rollback", "db", "rolled back")
        assert seen == []
    assert len(seen) == 1
    msg = json.loads(seen[0].content)
    assert msg["title"] == "Updock · nas: 1 rolled back, 1 updated" and msg["priority"] == 4
    assert msg["click"] == "https://u.lan"
    with n.batch():
        pass
    assert len(seen) == 1


def test_notifier_failures_logged_and_counted(caplog):
    n, _ = make_notifier("discord://1/SECRET", transport=lambda r: httpx.Response(500, text="down"))
    n.notify("update", "web", "updated")
    assert "notification to discord://1/••• failed: HTTP 500: down" in caplog.text
    assert "SECRET" not in caplog.text and n.counts[("discord", "failed")] == 1


def test_notifier_threaded_dispatch(monkeypatch):
    started = []
    monkeypatch.setattr(notify.threading, "Thread", lambda target, args, daemon:
                        type("T", (), {"start": lambda self: started.append(target(*args))})())
    n, seen = make_notifier("ntfy://a", threaded=True)
    n.notify("update", "web", "updated")
    assert len(seen) == 1 and started


def test_notifier_test_reports_every_target():
    FakeSMTP.instances.clear()
    n, seen = make_notifier("ntfy://a discord://1/t?events=error", smtp=True)
    res = n.test()
    assert [r["target"] for r in res] == ["email", "ntfy://ntfy.sh/a", "discord://1/•••"]
    assert all(r["ok"] for r in res) and len(seen) == 2  # test goes to every URL
    FakeSMTP.fail = OSError("refused")
    try:
        res = n.test()
    finally:
        FakeSMTP.fail = None
    assert res[0]["ok"] is False and res[0]["error"]


def test_notifier_templates(caplog):
    FakeSMTP.instances.clear()
    n, seen = make_notifier("json://hook json://other?title_tpl=URL%20%7B%7Bcount%7D%7D%20%7B%7Bnope%7D%7D",
                            smtp=True, UPDOCK_NOTIFY_TITLE="{{instance}}: {{headline}}",
                            UPDOCK_NOTIFY_LINE="{{container}} → {{to}} {{lines}}", UPDOCK_NOTIFY_BODY=" ")
    assert n.templates == {"title": "{{instance}}: {{headline}}", "line": "{{container}} → {{to}} {{lines}}"}
    assert "UPDOCK_NOTIFY_* line template: unknown placeholder(s) {{lines}}" in caplog.text
    assert "notification URL json://other title template: unknown placeholder(s) {{nope}}" in caplog.text
    n.notify("update", "web", "updated", {"to": {"version": "2"}})
    first, second = (json.loads(r.content) for r in seen)
    link = "[Open Updock](https://u.lan)"  # blank UPDOCK_NOTIFY_BODY = the built-in body
    assert first["title"] == "nas: web: updated to 2" and first["message"] == f"web → 2\n{link}"
    assert second["title"] == "URL 1" and second["message"] == f"web → 2\n{link}"  # URL template wins
    assert mails()[0]["Subject"] == "nas: web: updated to 2"  # email subject follows the title
