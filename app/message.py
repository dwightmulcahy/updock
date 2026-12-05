"""Short notification messages for chat and push services: a title plus one line per event,
in the markup each service understands (markdown, html, slack or plain text)."""
import re

from .email_render import _safe_url, duration
from .email_render import title as _email_title

MAX_LINES = 25
# Custom templates (UPDOCK_NOTIFY_TITLE / _BODY / _LINE, or ?title_tpl= … on a URL):
# {{name}} placeholders, filled with these values; \n is a new line. Nothing else runs.
BATCH_VARS = ("instance", "count", "headline", "events", "containers", "url")
TEMPLATE_VARS = {
    "title": BATCH_VARS,
    "body": BATCH_VARS + ("lines", "default", "link"),
    "line": ("container", "event", "what", "from", "to", "version", "image", "message",
             "reason", "duration", "notes", "default"),
}
_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
RENDERED = {"lines", "default", "link"}  # already in the channel's markup: not escaped again


def event_title(event):
    return "test" if event == "test" else _email_title(event)


def headline(items, instance, name=None):
    """Title shared with the email subject: 'web: updated to 2.0' or 'nas: 2 updated, …'.
    `name` turns an event into words (the email passes its own)."""
    name = name or event_title
    if len(items) == 1:
        i = items[0]
        text = f"{i.get('container') or instance}: {name(i['event'])}"
        ver = ((i.get("details") or {}).get("to") or {}).get("version")
        if i["event"] in ("update", "available", "approval") and ver:
            text += f" to {ver}"
        return text
    counts = {}
    for i in items:
        counts[i["event"]] = counts.get(i["event"], 0) + 1
    return f"{instance}: " + ", ".join(f"{n} {name(e)}" for e, n in sorted(counts.items()))


def _esc(text, markup):
    text = str(text)
    if markup in ("html", "slack"):
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if markup == "markdown":
        for ch in "\\`*_[]":
            text = text.replace(ch, "\\" + ch)
    return text


def _bold(text, markup):
    t = _esc(text, markup)
    return {"markdown": f"**{t}**", "html": f"<b>{t}</b>", "slack": f"*{t}*"}.get(markup, t)


def _link(url, label, markup):
    url = _safe_url(url)
    if not url:
        return ""
    if markup == "markdown":
        return f"[{_esc(label, markup)}]({url.replace(')', '%29')})"
    if markup == "html":
        return f'<a href="{_esc(url, "html").replace(chr(34), "&quot;")}">{_esc(label, markup)}</a>'
    if markup == "slack":
        return f"<{url.replace('|', '%7C')}|{_esc(label, markup)}>"
    return f"{label}: {url}"


def line(item, markup):
    d = item.get("details") or {}
    old, new = d.get("from") or {}, d.get("to") or {}
    who = item.get("container")
    parts = [_bold(who, markup) + ":" if who else "", _esc(event_title(item["event"]), markup)]
    if old.get("version") or new.get("version"):
        a, b = old.get("version"), new.get("version")
        parts.append(_esc(f"{a} → {b}" if a and b and a != b else (b or a), markup))
    elif not d and item.get("msg"):
        parts.append("· " + _esc(item["msg"], markup))
    if d.get("duration") is not None:
        parts.append(_esc(f"({duration(d['duration'])})", markup))
    out = " ".join(p for p in parts if p)
    if d.get("reason"):
        out += "\n  " + _esc(str(d["reason"]).strip().splitlines()[0][:300], markup)
    elif d and item.get("msg") and item["event"] in ("error", "rollback", "disk", "unhealthy",
                                                     "healthy", "self-update", "approval"):
        out += "\n  " + _esc(str(item["msg"])[:300], markup)
    notes = _link(d.get("notes"), "release notes", markup)
    if notes:
        out += f" · {notes}"
    return out


def unknown_placeholders(template, kind):
    """Placeholder names in `template` that a `kind` (title, body, line) template can't use."""
    return sorted({n for n in _PLACEHOLDER.findall(template or "")} - set(TEMPLATE_VARS[kind]))


def fill(template, values, markup):
    """Replace {{name}} with values[name] (escaped for `markup`; unknown names -> "")."""
    def one(m):
        v = values.get(m[1])
        if v is None:
            return ""
        return str(v) if m[1] in RENDERED else _esc(v, markup)
    return _PLACEHOLDER.sub(one, template.replace("\\n", "\n")).strip()


def line_values(item, markup):
    d = item.get("details") or {}
    old, new = d.get("from") or {}, d.get("to") or {}
    return {"container": item.get("container") or "", "event": item["event"],
            "what": event_title(item["event"]), "from": old.get("version"),
            "to": new.get("version"), "version": new.get("version") or old.get("version"),
            "image": new.get("ref") or new.get("image") or d.get("image"),
            "message": item.get("msg"), "reason": d.get("reason"),
            "duration": duration(d["duration"]) if d.get("duration") is not None else None,
            "notes": _safe_url(d.get("notes")) or None, "default": line(item, markup)}


def render(items, instance, url="", markup="markdown", templates=None):
    """(title, body) for one batch of events; `templates` = {"title", "body", "line"}
    (each optional) replace the built-in wording."""
    t = templates or {}
    shown = items[:MAX_LINES]
    lines = [fill(t["line"], line_values(i, markup), markup) if t.get("line") else line(i, markup)
             for i in shown]
    if len(items) > MAX_LINES:
        lines.append(_esc(f"…and {len(items) - MAX_LINES} more", markup))
    link = _link(url, "Open Updock", markup)
    default_body = "\n".join(lines + ([link] if link else []))
    head = headline(items, instance)
    batch = {"instance": instance, "count": len(items), "headline": head, "url": url or None,
             "events": ", ".join(sorted({i["event"] for i in items})),
             "containers": ", ".join(sorted({i["container"] for i in items if i.get("container")}))}
    title = fill(t["title"], batch, "text") if t.get("title") else f"Updock · {head}"
    body = fill(t["body"], {**batch, "lines": "\n".join(lines), "default": default_body,
                            "link": link or None}, markup) if t.get("body") else default_body
    return title, body
