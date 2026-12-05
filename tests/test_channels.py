import json

import httpx
import pytest

from app import channels
from app.channels import ChannelError, parse, severity, split_urls

ITEMS = [{"t": 1, "event": "update", "container": "web", "msg": "updated",
          "details": {"from": {"version": "1.0"}, "to": {"version": "2.0"}}}]
CTX = {"instance": "nas", "url": "https://updock.lan"}


def client(responses=None):
    """httpx client that records requests; `responses` maps a URL substring to a Response."""
    seen = []

    def handler(req):
        seen.append(req)
        for part, resp in (responses or {}).items():
            if part in str(req.url):
                return resp
        return httpx.Response(200, json={})
    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def send(url, responses=None, kind="success", title="Updock · web: updated", body="**web**: updated"):
    ch = parse(url)
    c, seen = client(responses)
    ch.send(c, title, body, kind, ITEMS, CTX)
    return ch, seen


def body(req):
    return json.loads(req.content)


# ---- parsing ----

@pytest.mark.parametrize("url,msg", [
    ("nope://x", "unknown notification URL 'nope'://"), ("plain text", "unknown notification URL"),
    ("ntfys://", "ntfy needs a topic"), ("gotify://host", "gotify needs"),
    ("discord://only-id", "discord needs"), ("slack://a/b", "slack needs"),
    ("mmost://host", "mattermost needs"), ("tgram://token", "telegram needs"),
    ("pover://token", "pushover needs"), ("matrix://host/#room", "matrix needs"),
    ("apprise://host", "apprise needs"), ("json:///path", "webhook needs a host"),
    ("jsons://h/?+X-A=b%0Ac", "line breaks"),
])
def test_invalid_urls(url, msg):
    with pytest.raises(ChannelError, match=msg):
        parse(url)


def test_events_and_aliases():
    ch = parse("discord://1/tok?events=rollback, error")
    assert ch.events == {"rollback", "error"} and ch.wants("error", {"update"})
    assert not ch.wants("update", {"update"})
    plain = parse("ntfy://alerts")
    assert plain.events is None and plain.wants("update", {"update"})
    assert parse("telegram://1:AB/5").service == "telegram"
    assert parse("pushover://u@t").service == "pushover"
    assert parse("mattermost://h/x").secure and parse("generic://h/x").service == "webhook"
    assert parse("generic+http://h/x").target == "http://h/x"


def test_template_query_params():
    ch = parse("ntfy://topic?title_tpl=%7B%7Bheadline%7D%7D&line_tpl=%7B%7Bcontainer%7D%7D&priority=4")
    assert ch.templates == {"title": "{{headline}}", "line": "{{container}}"}
    assert "tpl" not in ch.parts.query and ch.query == {"priority": "4"}
    assert parse("ntfy://topic").templates == {}


def test_split_urls():
    assert split_urls(" ntfy://a?events=update,error, discord://1/t\njsons://h/p ,\n") == \
        ["ntfy://a?events=update,error", "discord://1/t", "jsons://h/p"]
    assert split_urls(None) == []


def test_severity():
    assert severity([{"event": "update"}, {"event": "rollback"}]) == "failure"
    assert severity([{"event": "available"}]) == "warning"
    assert severity([{"event": "update"}]) == "success"
    assert severity([{"event": "other"}]) == "info"


# ---- services ----

def test_webhook():
    ch, seen = send("jsons://user:pw@ha.lan:8123/api/webhook/abc?+X-Token=s3cret&events=update")
    r = seen[0]
    assert str(r.url) == "https://ha.lan:8123/api/webhook/abc"
    assert r.headers["x-token"] == "s3cret" and r.headers["authorization"].startswith("Basic ")
    b = body(r)
    assert b["version"] == 1 and b["type"] == "success" and b["instance"] == "nas"
    assert b["events"][0]["container"] == "web" and b["events"][0]["details"]["to"]["version"] == "2.0"
    assert ch.redacted == "jsons://ha.lan:8123/api/webhook/abc" and "s3cret" not in ch.redacted
    _, seen = send("json://h/")
    assert str(seen[0].url) == "http://h/" and "authorization" not in seen[0].headers


def test_ntfy_public_and_self_hosted():
    ch, seen = send("ntfy://My-Topic", kind="failure")
    assert str(seen[0].url) == "https://ntfy.sh/"
    b = body(seen[0])
    assert b["topic"] == "My-Topic" and b["priority"] == 4 and b["markdown"] and b["click"] == CTX["url"]
    assert ch.redacted == "ntfy://ntfy.sh/My-Topic"
    _, seen = send("ntfys://ntfy.lan:8443/sub/path/topic?token=tk_abc")
    assert str(seen[0].url) == "https://ntfy.lan:8443/sub/path/"
    assert seen[0].headers["authorization"] == "Bearer tk_abc" and body(seen[0])["topic"] == "topic"
    _, seen = send("ntfy://u:p@ntfy.lan/t")
    assert str(seen[0].url) == "http://ntfy.lan/" and seen[0].headers["authorization"].startswith("Basic ")


def test_ntfy_without_link():
    ch = parse("ntfy://t")
    c, seen = client()
    ch.send(c, "t", "b", "info", ITEMS, {"instance": "x", "url": ""})
    assert "click" not in body(seen[0]) and body(seen[0])["priority"] == 2


def test_gotify():
    ch, seen = send("gotifys://push.lan:444/gotify/AppTok", kind="warning")
    r = seen[0]
    assert str(r.url) == "https://push.lan:444/gotify/message" and r.headers["x-gotify-key"] == "AppTok"
    b = body(r)
    assert b["priority"] == 5 and b["extras"]["client::display"]["contentType"] == "text/markdown"
    assert b["extras"]["client::notification"]["click"]["url"] == CTX["url"]
    assert ch.redacted == "gotifys://push.lan:444/gotify/•••"
    c, seen = client()
    parse("gotify://h/t").send(c, "t", "b", "info", ITEMS, {"url": ""})
    assert "client::notification" not in body(seen[0])["extras"]


def test_discord_truncates_and_blocks_mentions():
    ch, seen = send("discord://12345/TOKEN", body="x" * 3000)
    r = seen[0]
    assert str(r.url) == "https://discord.com/api/webhooks/12345/TOKEN"
    b = body(r)
    assert len(b["content"]) == 2000 and b["content"].endswith("…")
    assert b["allowed_mentions"] == {"parse": []} and ch.redacted == "discord://12345/•••"


def test_slack():
    ch, seen = send("slack://T1/B2/secret")
    assert str(seen[0].url) == "https://hooks.slack.com/services/T1/B2/secret"
    assert body(seen[0])["text"].startswith("*Updock") and ch.redacted == "slack://T1/B2/•••"
    assert ch.markup == "slack"


def test_mattermost():
    ch, seen = send("mmosts://chat.lan/hookid")
    assert str(seen[0].url) == "https://chat.lan/hooks/hookid"
    assert body(seen[0])["username"] == "Updock" and ch.redacted == "mmosts://chat.lan/•••"
    _, seen = send("mmost://chat.lan:8065/sub/h")
    assert str(seen[0].url) == "http://chat.lan:8065/sub/hooks/h"


def test_telegram_several_chats_and_errors():
    ch, seen = send("tgram://123456:ABC-def/111/-222", title="a<b", body="x" * 5000)
    assert [body(r)["chat_id"] for r in seen] == ["111", "-222"]
    assert str(seen[0].url) == "https://api.telegram.org/bot123456:ABC-def/sendMessage"
    b = body(seen[0])
    assert b["parse_mode"] == "HTML" and b["text"].startswith("<b>a&lt;b</b>") and len(b["text"]) == 4096
    assert ch.redacted == "tgram://•••/111/-222"
    with pytest.raises(RuntimeError) as e:
        send("tgram://123456:ABC-def/111/222",
             {"sendMessage": httpx.Response(400, text='{"description":"chat not found"}')})
    assert "HTTP 400" in str(e.value) and "123456:ABC-def" not in str(e.value)


def test_pushover():
    ch, seen = send("pover://UserKey@AppTok", kind="failure", body="y" * 2000)
    form = dict(x.split("=", 1) for x in seen[0].content.decode().split("&"))
    assert form["token"] == "AppTok" and form["user"] == "UserKey" and form["priority"] == "1"
    assert form["html"] == "1" and len(form["message"]) == 1024 and form["url_title"] == "Open+Updock"
    assert ch.redacted == "pover://•••@•••"
    c, seen = client()
    parse("pover://u@t").send(c, "t", "b", "info", ITEMS, {"url": ""})
    assert "url=" not in seen[0].content.decode()


def test_matrix_token_and_alias():
    resp = {"/directory/room/": httpx.Response(200, json={"room_id": "!abc:m.org"})}
    ch, seen = send("matrixs://syt_tok@m.org/#updates", resp, body="**x**\nline")
    assert "/directory/room/%23updates%3Am.org" in str(seen[0].url)
    put = seen[1]
    assert put.method == "PUT" and "/rooms/%21abc%3Am.org/send/m.room.message/" in str(put.url)
    assert put.headers["authorization"] == "Bearer syt_tok"
    assert body(put)["formatted_body"].endswith("<br>line") and ch.redacted == "matrixs://m.org/#updates:m.org"
    _, seen = send("matrix://tok@m.org/!room:other.org")
    assert seen[0].method == "PUT" and str(seen[0].url).startswith("http://m.org/_matrix/client/v3/rooms/%21room%3Aother.org")


def test_matrix_password_login_and_failures():
    resp = {"/login": httpx.Response(200, json={"access_token": "NEW"})}
    _, seen = send("matrixs://bot:pw@m.org/!r:m.org", resp)
    assert body(seen[0])["identifier"]["user"] == "bot" and seen[1].headers["authorization"] == "Bearer NEW"
    with pytest.raises(RuntimeError, match="HTTP 403"):
        send("matrixs://bot:pw@m.org/!r", {"/login": httpx.Response(403, text="nope")})
    with pytest.raises(RuntimeError, match="HTTP 404"):
        send("matrixs://t@m.org/#gone", {"/directory/": httpx.Response(404, text="no")})


def test_apprise_api():
    ch, seen = send("apprises://user:pw@apprise.lan:8000/api/my-key?tags=ops,home", kind="failure")
    r = seen[0]
    assert str(r.url) == "https://apprise.lan:8000/api/notify/my-key"
    b = body(r)
    assert b == {"title": "Updock · web: updated", "body": "**web**: updated", "type": "failure",
                 "format": "markdown", "tag": "ops,home"}
    assert r.headers["authorization"].startswith("Basic ") and ch.redacted == "apprises://apprise.lan:8000/api/•••"
    _, seen = send("apprise://h/k")
    assert "tag" not in body(seen[0]) and "authorization" not in seen[0].headers


def test_network_errors_are_scrubbed():
    ch = parse("discord://1/SECRETTOKEN")

    def boom(req):
        raise httpx.ConnectError(f"cannot reach {req.url}")
    c = httpx.Client(transport=httpx.MockTransport(boom))
    with pytest.raises(RuntimeError) as e:
        ch.send(c, "t", "b", "info", ITEMS, CTX)
    assert "ConnectError" in str(e.value) and "SECRETTOKEN" not in str(e.value) and "•••" in str(e.value)


def test_default_redaction_and_short_secrets():
    ch = channels.Channel.__new__(channels.Channel)
    ch.scheme, ch.parts, ch.secrets = "x", parse("json://h/p").parts, ["ab", "longsecret"]
    assert ch.redacted == "x://h/•••"
    assert ch.scrub("ab longsecret") == "ab •••"
    ch.parts = parse("discord://1/t").parts._replace(netloc="")
    assert ch.redacted == "x:///•••"
