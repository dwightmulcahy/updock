import pytest

from app.message import MAX_LINES, fill, headline, line, render, unknown_placeholders

UPD = {"event": "update", "container": "web", "msg": "updated",
       "details": {"from": {"version": "1.0"}, "to": {"version": "2.0"}, "duration": 12,
                   "notes": "https://github.com/x/y/releases/tag/v2.0"}}
ERR = {"event": "rollback", "container": "db", "msg": "unhealthy after 120s",
       "details": {"reason": "healthcheck failed\nsecond line", "from": {"version": "16"},
                   "to": {"version": "16"}}}


def test_headline():
    assert headline([UPD], "nas") == "web: updated to 2.0"
    assert headline([{"event": "disk", "container": None, "msg": "x"}], "nas") == "nas: disk space"
    assert headline([UPD, UPD, ERR], "nas") == "nas: 1 rolled back, 2 updated"


@pytest.mark.parametrize("markup,expected", [
    ("markdown",
     "**web**: updated 1.0 → 2.0 (12 s) · [release notes](https://github.com/x/y/releases/tag/v2.0)"),
    ("html", '<b>web</b>: updated 1.0 → 2.0 (12 s) · '
             '<a href="https://github.com/x/y/releases/tag/v2.0">release notes</a>'),
    ("slack", "*web*: updated 1.0 → 2.0 (12 s) · <https://github.com/x/y/releases/tag/v2.0|release notes>"),
    ("text", "web: updated 1.0 → 2.0 (12 s) · release notes: https://github.com/x/y/releases/tag/v2.0"),
])
def test_line_markups(markup, expected):
    assert line(UPD, markup) == expected


def test_line_reason_message_and_escaping():
    assert line(ERR, "markdown") == "**db**: rolled back 16\n  healthcheck failed"
    unhealthy = {"event": "unhealthy", "container": "a_b", "msg": "unhealthy for 3 checks",
                 "details": {"image": "x"}}
    assert line(unhealthy, "markdown") == "**a\\_b**: unhealthy\n  unhealthy for 3 checks"
    plain = {"event": "test", "container": None, "msg": "<hi> & *you*"}
    assert line(plain, "html") == "test · &lt;hi&gt; &amp; *you*"
    assert line(plain, "slack") == "test · &lt;hi&gt; &amp; *you*"
    assert line(plain, "markdown") == "test · <hi> & \\*you\\*"
    bad = {"event": "update", "container": "x", "details": {"notes": "javascript:alert(1)"}}
    assert "javascript" not in line(bad, "markdown")
    odd = {"event": "update", "container": "x", "details": {"notes": "https://a/b)c"}}
    assert "(https://a/b%29c)" in line(odd, "markdown")
    one = {"event": "available", "container": "x", "details": {"to": {"version": "3"}}}
    assert line(one, "text") == "x: update available 3"


def test_render_caps_and_link():
    title, body = render([UPD] * (MAX_LINES + 3), "nas", "https://updock.lan", "markdown")
    assert title == f"Updock · nas: {MAX_LINES + 3} updated"
    assert body.splitlines()[-2] == "…and 3 more"
    assert body.splitlines()[-1] == "[Open Updock](https://updock.lan)"
    assert render([UPD], "nas")[1].count("\n") == 0


def test_templates():
    t = {"title": "{{instance}} · {{count}} event(s): {{events}}",
         "line": "{{container}} {{what}} {{from}} → {{to}} ({{duration}}) {{notes}}",
         "body": "{{lines}}\\n{{link}}"}
    title, body = render([UPD, ERR], "nas", "https://updock.lan", "markdown", t)
    assert title == "nas · 2 event(s): rollback, update"
    assert body.splitlines() == [
        "web updated 1.0 → 2.0 (12 s) https://github.com/x/y/releases/tag/v2.0",
        "db rolled back 16 → 16 ()",
        "[Open Updock](https://updock.lan)"]
    # only the title: the body keeps the built-in wording
    title, body = render([UPD], "nas", "", "markdown", {"title": "{{headline}}"})
    assert title == "web: updated to 2.0" and body == line(UPD, "markdown")
    # {{default}} and missing values; values escaped for the markup, rendered parts not
    odd = {"event": "error", "container": "a_b", "msg": "<boom>", "details": {}}
    assert render([odd], "nas", "", "html", {"line": "{{container}}: {{message}} {{reason}}|{{bogus}}"})[1] \
        == "a_b: &lt;boom&gt; |"
    assert render([odd], "nas", "", "markdown", {"body": "! {{default}}", "line": "{{container}}"})[1] == "! a\\_b"
    assert fill("{{ count }}x", {"count": 3}, "text") == "3x"


def test_unknown_placeholders():
    assert unknown_placeholders("{{lines}} {{container}} {{nope}}", "body") == ["container", "nope"]
    assert unknown_placeholders("{{container}}", "line") == [] and unknown_placeholders("", "title") == []
