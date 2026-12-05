"""Notification channels configured as URLs (UPDOCK_NOTIFY_URLS), in Apprise's URL format so
existing URLs can be copied over. Built in, using httpx only:

  json:// jsons://         generic webhook (JSON POST): Home Assistant, n8n, Node-RED, scripts
  ntfy:// ntfys://         ntfy (ntfy://topic = ntfy.sh, ntfys://host/topic = your server)
  gotify:// gotifys://     Gotify (gotifys://host/token)
  discord://               Discord webhook (discord://webhook_id/webhook_token)
  slack://                 Slack incoming webhook (slack://T…/B…/xxxx)
  mmost:// mmosts://       Mattermost incoming webhook (mmosts://host/hook_id)
  tgram://                 Telegram bot (tgram://bot_token/chat_id[/chat_id…])
  pover://                 Pushover (pover://user_key@app_token)
  matrix:// matrixs://     Matrix (matrixs://access_token@host/#room or user:pass@host/#room)
  apprise:// apprises://   an Apprise API server (apprises://host/config_key): every other service

Every URL may end with `?events=rollback,error,…` to choose its events; without it the URL
gets UPDOCK_NOTIFY_EVENTS. `?title_tpl=`, `?body_tpl=` and `?line_tpl=` (URL-encoded) override
UPDOCK_NOTIFY_TITLE / _BODY / _LINE for that URL. Tokens are never logged: errors and the UI show a redacted URL."""
import re
import uuid
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

import httpx

FAILURE = {"error", "rollback", "unhealthy"}
WARNING = {"available", "approval", "disk"}
SUCCESS = {"update", "healthy", "deploy", "self-update", "delete", "test"}
UNSAFE = re.compile(r"[\r\n]")


class ChannelError(ValueError):
    """A URL that can't be used (unknown service, missing token)."""


def severity(items):
    """failure / warning / success / info: the worst among the items."""
    events = {i["event"] for i in items}
    if events & FAILURE:
        return "failure"
    if events & WARNING:
        return "warning"
    if events & SUCCESS:
        return "success"
    return "info"


class Channel:
    """One configured URL. Subclasses set `service`, parse in `setup()` and post in `deliver()`."""
    service = ""
    markup = "markdown"  # markdown, html, slack or text: see message.render

    def __init__(self, url, scheme, parts, query, events, templates=None):
        self.url, self.scheme, self.parts, self.query = url, scheme, parts, query
        self.events = events  # set, or None = UPDOCK_NOTIFY_EVENTS
        self.templates = templates or {}  # ?title_tpl= / body_tpl= / line_tpl= (win over the env)
        self.secrets = [s for s in (parts.password, parts.username) if s]
        self.setup()

    # ---- helpers
    @property
    def secure(self):
        return self.scheme.endswith("s")

    def http(self):
        return "https" if self.secure else "http"

    def path_parts(self):
        return [unquote(p) for p in self.parts.path.split("/") if p]

    def secret(self, value):
        if value:
            self.secrets.append(value)
        return value

    def scrub(self, text):
        """Remove tokens from an error message (httpx errors can contain the request URL)."""
        text = str(text)
        for s in sorted(set(self.secrets), key=len, reverse=True):
            if len(s) >= 3:
                text = text.replace(s, "•••").replace(quote(s, safe=""), "•••")
        return text

    @property
    def redacted(self):
        host = self.parts.hostname or ""
        return f"{self.scheme}://{self.scrub(host) if host else ''}/•••"

    def wants(self, event, default_events):
        return event in (self.events if self.events is not None else default_events)

    # ---- subclass API
    def setup(self):
        """Read the service's parts from the URL (raise ChannelError when something is missing)."""

    def deliver(self, client, title, body, kind, items, ctx):  # pragma: no cover - abstract
        raise NotImplementedError

    def send(self, client, title, body, kind, items, ctx):
        try:
            r = self.deliver(client, title, body, kind, items, ctx)
        except httpx.HTTPError as e:
            raise RuntimeError(self.scrub(f"{type(e).__name__}: {e}")) from None
        if r is not None and r.status_code >= 400:
            raise RuntimeError(self.scrub(f"HTTP {r.status_code}: {r.text[:200].strip()}"))


class Json(Channel):
    service, markup = "webhook", "markdown"

    def setup(self):
        self.headers = {k[1:]: v for k, v in self.query.items() if k.startswith("+")}
        for v in self.headers.values():
            self.secret(v)
        if UNSAFE.search("".join(self.headers)) or UNSAFE.search("".join(self.headers.values())):
            raise ChannelError("header names and values can't contain line breaks")
        if not self.parts.hostname:
            raise ChannelError("webhook needs a host: jsons://host/path")
        port = f":{self.parts.port}" if self.parts.port else ""
        self.target = f"{self.http()}://{self.parts.hostname}{port}{self.parts.path or '/'}"

    @property
    def redacted(self):
        port = f":{self.parts.port}" if self.parts.port else ""
        return f"{self.scheme}://{self.parts.hostname}{port}{self.parts.path}"

    def deliver(self, client, title, body, kind, items, ctx):
        payload = {"version": 1, "title": title, "message": body, "type": kind,
                   "instance": ctx.get("instance"), "url": ctx.get("url") or None,
                   "events": [{"event": i["event"], "container": i.get("container"),
                               "message": i.get("msg"), "time": i.get("t"),
                               "details": i.get("details") or {}} for i in items]}
        auth = (unquote(self.parts.username), unquote(self.parts.password or "")) \
            if self.parts.username else None
        return client.post(self.target, json=payload, headers=self.headers, auth=auth)


class Ntfy(Channel):
    service = "ntfy"
    PRIORITY = {"failure": 4, "warning": 3, "success": 3, "info": 2}

    def setup(self):
        path = self.path_parts()
        host = self.parts.hostname
        if path:  # ntfy://host/topic
            self.base = f"{self.http()}://{host}" + (f":{self.parts.port}" if self.parts.port else "")
            self.topic = path[-1]
            if len(path) > 1:
                self.base += "/" + "/".join(path[:-1])
        else:      # ntfy://topic -> ntfy.sh
            if not host:
                raise ChannelError("ntfy needs a topic: ntfy://topic or ntfys://host/topic")
            self.base, self.topic = "https://ntfy.sh", unquote(self.parts.netloc.split("@")[-1])
        self.token = self.secret(self.query.get("token") or self.query.get("auth"))

    @property
    def redacted(self):
        return f"{self.scheme}://{self.base.split('://', 1)[1]}/{self.topic}"

    def deliver(self, client, title, body, kind, items, ctx):
        payload = {"topic": self.topic, "title": title, "message": body, "markdown": True,
                   "priority": self.PRIORITY[kind], "tags": ["whale"]}
        if ctx.get("url"):
            payload["click"] = ctx["url"]
        headers, auth = {}, None
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.parts.username:
            auth = (unquote(self.parts.username), unquote(self.parts.password or ""))
        return client.post(self.base + "/", json=payload, headers=headers, auth=auth)


class Gotify(Channel):
    service = "gotify"
    PRIORITY = {"failure": 8, "warning": 5, "success": 4, "info": 2}

    def setup(self):
        path = self.path_parts()
        if not (self.parts.hostname and path):
            raise ChannelError("gotify needs a host and an app token: gotifys://host/token")
        self.token = self.secret(path[-1])
        port = f":{self.parts.port}" if self.parts.port else ""
        self.base = f"{self.http()}://{self.parts.hostname}{port}" + \
            "".join(f"/{p}" for p in path[:-1])

    @property
    def redacted(self):
        return f"{self.scheme}://{self.base.split('://', 1)[1]}/•••"

    def deliver(self, client, title, body, kind, items, ctx):
        payload = {"title": title, "message": body, "priority": self.PRIORITY[kind],
                   "extras": {"client::display": {"contentType": "text/markdown"}}}
        if ctx.get("url"):
            payload["extras"]["client::notification"] = {"click": {"url": ctx["url"]}}
        return client.post(f"{self.base}/message", json=payload, headers={"X-Gotify-Key": self.token})


class Discord(Channel):
    service = "discord"
    LIMIT = 2000

    def setup(self):
        path = self.path_parts()
        if not (self.parts.netloc and path):
            raise ChannelError("discord needs the webhook id and token: discord://id/token")
        self.hook_id, self.token = self.parts.netloc, self.secret(path[0])

    @property
    def redacted(self):
        return f"discord://{self.hook_id}/•••"

    def deliver(self, client, title, body, kind, items, ctx):
        text = f"**{title}**\n{body}"
        if len(text) > self.LIMIT:
            text = text[:self.LIMIT - 1] + "…"
        return client.post(f"https://discord.com/api/webhooks/{self.hook_id}/{self.token}",
                           json={"username": "Updock", "content": text,
                                 "allowed_mentions": {"parse": []}})


class Slack(Channel):
    service, markup = "slack", "slack"

    def setup(self):
        tokens = [self.parts.netloc] + self.path_parts()
        if len(tokens) < 3 or not all(tokens[:3]):
            raise ChannelError("slack needs the three webhook tokens: slack://T…/B…/xxxx")
        self.tokens = tokens[:3]
        self.secret(self.tokens[2])

    @property
    def redacted(self):
        return f"slack://{self.tokens[0]}/{self.tokens[1]}/•••"

    def deliver(self, client, title, body, kind, items, ctx):
        return client.post("https://hooks.slack.com/services/" + "/".join(self.tokens),
                           json={"text": f"*{title}*\n{body}"})


class Mattermost(Channel):
    service = "mattermost"

    def setup(self):
        path = self.path_parts()
        if not (self.parts.hostname and path):
            raise ChannelError("mattermost needs a host and a hook id: mmosts://host/hook_id")
        self.hook = self.secret(path[-1])
        port = f":{self.parts.port}" if self.parts.port else ""
        self.base = f"{self.http()}://{self.parts.hostname}{port}" + \
            "".join(f"/{p}" for p in path[:-1])

    @property
    def redacted(self):
        return f"{self.scheme}://{self.base.split('://', 1)[1]}/•••"

    def deliver(self, client, title, body, kind, items, ctx):
        return client.post(f"{self.base}/hooks/{self.hook}",
                           json={"username": "Updock", "text": f"**{title}**\n{body}"})


class Telegram(Channel):
    service, markup = "telegram", "html"
    LIMIT = 4096

    def setup(self):
        # the bot token has a ':' (123456:ABC…), so read it from the raw netloc
        self.bot = self.secret(unquote(self.parts.netloc))
        self.chats = self.path_parts()
        if not (self.bot and self.chats):
            raise ChannelError("telegram needs a bot token and a chat id: tgram://token/chat_id")

    @property
    def redacted(self):
        return f"tgram://•••/{'/'.join(self.chats)}"

    def deliver(self, client, title, body, kind, items, ctx):
        text = f"<b>{_html(title)}</b>\n{body}"
        if len(text) > self.LIMIT:
            text = text[:self.LIMIT - 1] + "…"
        r = None
        for chat in self.chats:
            r = client.post(f"https://api.telegram.org/bot{self.bot}/sendMessage",
                            json={"chat_id": chat, "text": text, "parse_mode": "HTML",
                                  "disable_web_page_preview": True})
            if r.status_code >= 400:
                return r
        return r


class Pushover(Channel):
    service, markup = "pushover", "html"
    PRIORITY = {"failure": 1, "warning": 0, "success": 0, "info": -1}
    LIMIT = 1024

    def setup(self):
        self.user = self.secret(unquote(self.parts.username or ""))
        self.token = self.secret(self.parts.hostname and unquote(self.parts.netloc.split("@")[-1]))
        if not (self.user and self.token):
            raise ChannelError("pushover needs a user key and an app token: pover://user@token")

    @property
    def redacted(self):
        return "pover://•••@•••"

    def deliver(self, client, title, body, kind, items, ctx):
        data = {"token": self.token, "user": self.user, "title": title[:250],
                "message": body[:self.LIMIT], "html": 1, "priority": self.PRIORITY[kind]}
        if ctx.get("url"):
            data.update(url=ctx["url"], url_title="Open Updock")
        return client.post("https://api.pushover.net/1/messages.json", data=data)


class Matrix(Channel):
    service, markup = "matrix", "html"

    def setup(self):
        room = "/".join(self.path_parts()) or (f"#{self.parts.fragment}" if self.parts.fragment else "")
        if not (self.parts.hostname and room and self.parts.username):
            raise ChannelError("matrix needs a token (or user:password), a host and a room: "
                               "matrixs://token@host/#room")
        server = self.parts.hostname
        if room[0] in "#!" and ":" not in room:
            room = f"{room}:{server}"
        self.room = room
        port = f":{self.parts.port}" if self.parts.port else ""
        self.base = f"{self.http()}://{server}{port}/_matrix/client/v3"
        self.user = unquote(self.parts.username)
        self.password = self.secret(unquote(self.parts.password)) if self.parts.password else None
        self.token = None if self.password else self.secret(self.user)

    @property
    def redacted(self):
        return f"{self.scheme}://{self.parts.hostname}/{self.room}"

    def deliver(self, client, title, body, kind, items, ctx):
        token = self.token
        if token is None:
            r = client.post(f"{self.base}/login", json={
                "type": "m.login.password", "password": self.password,
                "identifier": {"type": "m.id.user", "user": self.user}})
            if r.status_code >= 400:
                return r
            token = self.secret(r.json().get("access_token"))
        h = {"Authorization": f"Bearer {token}"}
        room = self.room
        if room.startswith("#"):
            r = client.get(f"{self.base}/directory/room/{quote(room, safe='')}", headers=h)
            if r.status_code >= 400:
                return r
            room = r.json().get("room_id")
        plain = re.sub(r"<[^>]+>", "", f"{title}\n{body}")
        return client.put(f"{self.base}/rooms/{quote(room, safe='')}/send/m.room.message/"
                          f"{uuid.uuid4().hex}", headers=h,
                          json={"msgtype": "m.text", "body": plain, "format": "org.matrix.custom.html",
                                "formatted_body": f"<b>{_html(title)}</b><br>{body.replace(chr(10), '<br>')}"})


class AppriseApi(Channel):
    """An Apprise API server (caronc/apprise-api) holding the real notification URLs
    under a config key: Updock posts there, Apprise fans out to its 100+ services."""
    service = "apprise"
    TYPES = {"failure": "failure", "warning": "warning", "success": "success", "info": "info"}

    def setup(self):
        path = self.path_parts()
        if not (self.parts.hostname and path):
            raise ChannelError("apprise needs a host and a config key: apprises://host/key")
        self.key = self.secret(path[-1])
        port = f":{self.parts.port}" if self.parts.port else ""
        self.base = f"{self.http()}://{self.parts.hostname}{port}" + \
            "".join(f"/{p}" for p in path[:-1])
        self.tags = self.query.get("tags") or self.query.get("tag")

    @property
    def redacted(self):
        return f"{self.scheme}://{self.base.split('://', 1)[1]}/•••"

    def deliver(self, client, title, body, kind, items, ctx):
        payload = {"title": title, "body": body, "type": self.TYPES[kind], "format": "markdown"}
        if self.tags:
            payload["tag"] = self.tags
        auth = (unquote(self.parts.username), unquote(self.parts.password or "")) \
            if self.parts.username else None
        return client.post(f"{self.base}/notify/{quote(self.key, safe='')}", json=payload, auth=auth)


SCHEMES = {"json": Json, "jsons": Json, "ntfy": Ntfy, "ntfys": Ntfy, "gotify": Gotify,
           "gotifys": Gotify, "discord": Discord, "slack": Slack, "mmost": Mattermost,
           "mmosts": Mattermost, "tgram": Telegram, "pover": Pushover, "matrix": Matrix,
           "matrixs": Matrix, "apprise": AppriseApi, "apprises": AppriseApi}
# Watchtower / shoutrrr spellings for the same services
ALIASES = {"telegram": "tgram", "pushover": "pover", "mattermost": "mmosts", "generic": "jsons",
           "generic+https": "jsons", "generic+http": "json"}


def _html(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def parse(url):
    """URL -> Channel; ChannelError for unknown services or missing parts."""
    url = (url or "").strip()
    scheme, sep, _ = url.partition("://")
    scheme = ALIASES.get(scheme.lower(), scheme.lower())
    if not sep or scheme not in SCHEMES:
        known = ", ".join(sorted({s for s in SCHEMES}))
        raise ChannelError(f"unknown notification URL {scheme or url[:12]!r}:// (supported: {known})")
    rest = url.split("://", 1)[1]
    parts = urlsplit(f"{scheme}://{rest}")
    # '+' starts a header name (Apprise's ?+X-Token=…), so it must not become a space
    query = dict(parse_qsl(parts.query.replace("+", "%2B"), keep_blank_values=True))
    events = query.pop("events", None)
    events = {e.strip() for e in events.split(",") if e.strip()} if events is not None else None
    templates = {k: query.pop(f"{k}_tpl") for k in ("title", "body", "line") if f"{k}_tpl" in query}
    parts = parts._replace(query=urlencode(query))
    return SCHEMES[scheme](url, scheme, parts, query, events, templates)


def split_urls(value):
    """URLs separated by commas, spaces or new lines (commas inside ?events= are kept)."""
    out = []
    for token in re.split(r"[\s]+", (value or "").strip()):
        for piece in re.split(r",(?=[a-z][a-z0-9+]*://)", token):
            piece = piece.strip().rstrip(",")
            if piece:
                out.append(piece)
    return out
