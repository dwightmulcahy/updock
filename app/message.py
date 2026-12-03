"""Short notification messages for chat and push services: a title plus one line per event,
in the markup each service understands (markdown, html, slack or plain text)."""
from .email_render import _safe_url, duration
from .email_render import title as _email_title

MAX_LINES = 25


def event_title(event):
    return "test" if event == "test" else _email_title(event)


def headline(items, instance, name=None):
    """Title shared with the email subject: 'web: updated to 2.0' or 'qnap: 2 updated, …'.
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


def render(items, instance, url="", markup="markdown"):
    """(title, body) for one batch of events."""
    lines = [line(i, markup) for i in items[:MAX_LINES]]
    if len(items) > MAX_LINES:
        lines.append(_esc(f"…and {len(items) - MAX_LINES} more", markup))
    link = _link(url, "Open Updock", markup)
    if link:
        lines.append(link)
    return f"Updock · {headline(items, instance)}", "\n".join(lines)
