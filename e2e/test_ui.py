import re
import time
from datetime import UTC

from playwright.sync_api import expect


def row(page, name):
    return page.locator(f'tr.row[data-name="{name}"]')

def menu_item(page, name):
    """A row-menu button, opening its section ("Container", "Update settings", …) first."""
    menu = page.locator("#menu")
    btn = menu.get_by_role("button", name=name, include_hidden=True).first
    if not btn.count():
        return menu.get_by_role("button", name=name)
    sec = btn.evaluate("b => b.closest('.msubs') ? b.closest('.msubs').dataset.s : null")
    if sec is not None and not btn.is_visible():
        menu.locator(f'button.msub[data-s="{sec}"]').click()
    return menu.get_by_role("button", name=name)



def test_lists_containers_and_filters(page):
    expect(page.locator("tr.row")).to_have_count(4)
    page.fill("#q", "priv")
    expect(page.locator("tr.row")).to_have_count(1)
    page.fill("#q", "")
    page.get_by_role("button", name=re.compile("^Stopped")).click()
    expect(page.locator("tr.row")).to_have_count(1)
    expect(row(page, "old-tool")).to_be_visible()
    page.get_by_role("button", name=re.compile("^All")).click()
    expect(page.locator("tr.row")).to_have_count(4)


def test_schedule_strip_sits_below_the_header(page, monkeypatch):
    from app import main
    bar = page.locator("#schedbar")
    expect(bar).to_have_text(re.compile("Schedule off"))
    expect(bar).to_have_class(re.compile("off"))
    assert page.locator("header #next").count() == 0
    monkeypatch.setitem(main.next_run, "t", 1893456000)
    page.reload()
    expect(bar.locator("#next")).to_have_text(re.compile(r"^Next update: "))
    expect(bar).not_to_have_class(re.compile("off"))
    hdr, strip = page.locator("header").bounding_box(), bar.bounding_box()
    assert strip["y"] >= hdr["y"] + hdr["height"] - 1


def test_check_all_shows_progress_and_summary(page):
    page.click("#btn-check-all")
    expect(page.locator("#runbar")).to_contain_text("finished", timeout=10000)
    expect(page.locator("#runbar")).to_contain_text("update available")
    expect(row(page, "web")).to_contain_text("2.0.0")
    expect(row(page, "web").get_by_role("button", name="Update")).to_be_visible()
    expect(row(page, "db")).to_contain_text("up to date")
    expect(row(page, "private").get_by_role("button", name="Add login")).to_be_visible()
    page.get_by_role("button", name=re.compile("^Updates")).click()
    expect(page.locator("tr.row")).to_have_count(1)


def test_update_from_row(page, up):
    up.check_only("web")
    page.reload()
    row(page, "web").get_by_role("button", name="Update").click()
    expect(row(page, "web")).to_contain_text("updated", timeout=10000)
    assert up.d.ctrs["web"]["Image"] == "sha256:new"


def test_expand_row_shows_details(page):
    row(page, "web").click()
    detail = page.locator("tr.detail")
    expect(detail).to_contain_text("Running")
    expect(detail).to_contain_text("Compose: shop / web")


def test_row_menu(page):
    row(page, "db").locator("button.more").click()
    menu = page.locator("#menu")
    expect(menu).to_be_visible()
    expect(menu).to_contain_text("Versions…")
    # short at first: the rest is in sections that open in place, one at a time
    for item in ("Schedule…", "Docker logs…", "Recreate (same image)"):
        expect(menu.get_by_role("button", name=item)).to_be_hidden()
    menu.get_by_role("button", name="Update settings").click()
    expect(menu.get_by_role("button", name="Schedule…")).to_be_visible()
    expect(menu.get_by_role("button", name="Update settings")).to_have_attribute("aria-expanded", "true")
    menu.get_by_role("button", name="Logs & details").click()
    expect(menu.get_by_role("button", name="Docker logs…")).to_be_visible()
    expect(menu.get_by_role("button", name="Schedule…")).to_be_hidden()
    expect(menu).to_be_visible()  # opening a section doesn't close the menu
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()


def test_power_actions_from_the_menu(page, up):
    r = row(page, "web")
    r.locator("button.more").click()
    for label in ("Restart", "Pause", "Stop…"):
        expect(menu_item(page, label)).to_be_visible()
    page.once("dialog", lambda d: d.accept())
    menu_item(page, "Stop…").click()
    deadline = time.time() + 5
    while not getattr(up.d, "stopped", None) and time.time() < deadline:
        time.sleep(0.05)
    assert up.d.stopped == [up.d.ctrs["web"]["Id"]]
    up.d.ctrs["web"]["State"] = {"Running": False}
    page.reload()
    row(page, "web").locator("button.more").click()
    expect(menu_item(page, "Start")).to_be_visible()
    expect(menu_item(page, "Restart")).to_have_count(0)


def test_prune_unused_images(page, up):
    up.d.images["sha256:junk"] = {"Id": "sha256:junk", "Config": {}, "Size": 250_000_000}
    page.click("header button.more")
    page.get_by_role("button", name="Prune unused images…").click()
    expect(page.locator("#pruneinfo")).to_contain_text("2 unused images, about 250 MB")
    page.click("#prunego")
    expect(page.locator("#pruneinfo")).to_contain_text("Removed 2 images, 250 MB freed.")
    assert "sha256:junk" not in up.d.images


def test_docker_logs_and_inspect(page, up):
    up.d.ctrs["web"]["Config"]["Env"] = ["SECRET_KEY=abc", "TZ=UTC"]
    r = row(page, "web")
    r.locator("button.more").click()
    menu_item(page, "Docker logs…").click()
    expect(page.locator("#cvtitle")).to_have_text("Docker logs: web")
    expect(page.locator("#cvout")).to_contain_text("hello")
    page.select_option("#cvtail", "1000")
    expect(page.locator("#cvout")).to_contain_text("world")
    assert up.d.logs_tail == 1000
    page.keyboard.press("Escape")
    r.locator("button.more").click()
    menu_item(page, "Inspect…").click()
    expect(page.locator("#cvout")).to_contain_text('"SECRET_KEY=•••"')
    expect(page.locator("#cvout")).to_contain_text('"TZ=UTC"')
    expect(page.locator("#cvtail")).to_be_hidden()


def test_versions_dialog_lists_tags(page):
    row(page, "web").locator("button.more").click()
    page.get_by_role("button", name="Versions…").click()
    expect(page.locator("#vsel option")).to_have_count(3)


def test_tag_rules_filter_versions_and_show_in_detail(page, up):
    up.d.ctrs["web"]["Config"]["Labels"]["updock.tag.exclude"] = "^1\\."
    page.reload()
    r = row(page, "web")
    r.locator("button.more").click()
    page.get_by_role("button", name="Versions…").click()
    expect(page.locator("#vsel option")).to_have_count(2)
    expect(page.locator("#vinfo")).to_contain_text("1 hidden by updock.tag.include / updock.tag.exclude")
    page.keyboard.press("Escape")
    r.click()
    expect(page.locator("tr.detail")).to_contain_text("tags: exclude ^1\\.")


def test_group_by_project_and_project_run(page):
    page.check("#group")
    grp = page.locator("tr.grp", has_text="shop")
    expect(grp).to_contain_text("2 containers")
    grp.get_by_role("button", name="Check").click()
    expect(page.locator("#runbar")).to_contain_text("finished", timeout=10000)
    expect(page.locator("#runbar")).to_contain_text("2 containers")


def test_project_of_one_container_is_just_its_row(page, up):
    up.d.ctrs["private"]["Config"]["Labels"] = {"com.docker.compose.project": "aaa"}
    page.reload()
    page.check("#group")
    expect(page.locator("tr.grp", has_text="shop")).to_have_count(1)
    expect(page.locator("tr.grp", has_text="aaa")).to_have_count(0)  # no header to expand
    expect(row(page, "private")).to_be_visible()
    # projects first, then single rows (even "aaa"), then containers in no project
    order = page.eval_on_selector_all("#rows > tr", "trs => trs.map(t => t.textContent)")
    pos = lambda text: next(i for i, t in enumerate(order) if text in t)  # noqa: E731
    assert pos("shop") < pos("private") < pos("Not in a Compose project")
    page.click("#gcollapse")  # Collapse all hides shop's rows, not the solo one
    expect(row(page, "web")).to_have_count(0)
    expect(row(page, "private")).to_be_visible()
    page.click("#gexpand")
    up.d.ctrs["private"]["Config"]["Labels"] = {}


def test_group_of_stopped_containers_is_dimmed(page, up):
    page.check("#group")
    shop = page.locator("tr.grp", has_text="shop")
    expect(shop).not_to_have_class(re.compile(r"\bstopped\b"))
    expect(shop).not_to_contain_text("stopped")
    up.d.ctrs["db"]["State"] = {"Running": False}
    page.reload()
    expect(shop).to_contain_text("1 stopped")
    expect(shop).not_to_have_class(re.compile(r"\bstopped\b"))
    up.d.ctrs["web"]["State"] = {"Running": False}
    page.reload()
    expect(shop).to_contain_text("all stopped")
    expect(shop).to_have_class(re.compile(r"\bstopped\b"))


def test_add_login_prefills_registry(page, up):
    up.check_only("private")
    page.reload()
    row(page, "private").get_by_role("button", name="Add login").click()
    expect(page.locator("#ldlg")).to_be_visible()
    expect(page.locator("#lhost")).to_have_value("ghcr.io")


def test_logs_panel_filters(page, up):
    up.check_only("db")
    up.check_only("web")
    page.reload()
    page.get_by_role("link", name="Logs").click()
    expect(page.locator(".le").first).to_be_visible()
    page.fill("input[placeholder^='Search messages']", "update available")
    expect(page.locator(".le .m", has_text="update available").first).to_be_visible()


def test_theme_toggle_persists(page):
    assert page.evaluate("document.documentElement.dataset.theme") is None  # auto
    page.click("header button.more")
    page.get_by_role("button", name=re.compile("^Theme: auto")).click()
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == bg == "rgb(244, 246, 249)"


def test_mobile_layout_fits_screen(browser, server, up):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
    p = ctx.new_page()
    p.goto(server)
    p.wait_for_selector("tr.row")
    expect(p.locator("thead")).to_be_hidden()
    assert p.evaluate("document.documentElement.scrollWidth") <= 390
    expect(p.locator('tr.row[data-name="web"]').get_by_role("button", name="Check")).to_be_in_viewport()
    ctx.close()


def test_header_and_table_header_stay_put(browser, server, up):
    for i in range(40):  # enough rows to scroll
        c = dict(up.d.ctrs["db"], Name=f"/extra{i}", Id=f"{i:064d}")
        up.d.ctrs[f"extra{i}"] = c
    ctx = browser.new_context(viewport={"width": 1200, "height": 600})
    p = ctx.new_page()
    p.goto(server)
    p.wait_for_selector('tr.row[data-name="extra39"]')
    p.evaluate("window.scrollTo(0, 1500)")
    assert p.evaluate("window.scrollY") > 500
    top = p.evaluate("document.getElementById('top').getBoundingClientRect().top")
    th = p.evaluate("document.querySelector('thead th').getBoundingClientRect().top")
    height = p.evaluate("document.getElementById('top').offsetHeight")
    assert top == 0 and abs(th - height) <= 1
    ctx.close()


def test_tabs_and_about(page, up):
    nav = page.locator("nav.page-nav")
    expect(nav.locator("a[aria-current=page]")).to_have_text("Containers")
    nav.get_by_role("link", name="About").click()
    expect(page.locator("#tab-containers")).to_be_hidden()
    expect(page.locator("#about-settings")).to_contain_text("Remove old images")
    expect(page.locator("#about-build")).to_contain_text("Docker engine")
    assert page.url.endswith("#about")
    page.reload()  # the tab survives a reload
    expect(nav.locator("a[aria-current=page]")).to_have_text("About")
    nav.get_by_role("link", name="Containers").click()
    row(page, "db").locator("button.more").click()
    menu_item(page, "Updock's log for it").click()
    expect(page.locator("#tab-logs")).to_be_visible()
    assert page.url.endswith("#logs")


def test_status_icon_and_check_after_update(page, up):
    up.check_only("web")
    page.reload()
    expect(row(page, "web").locator(".sicon.up")).to_have_attribute("title", "update available")
    expect(page.locator("thead th")).to_have_count(7)
    up.update("web")  # an updated container is on the latest version: show the check mark
    page.reload()
    expect(row(page, "web").locator(".sicon.ok")).to_have_attribute("title", "updated")
    expect(row(page, "web").locator(".ver .same")).to_be_visible()


def test_pinned_update_is_shown_but_not_offered(page, up):
    up.state["web"].update(job="update-available", update_available=True, latest={"version": "2.0"})
    up.pin("web", True)
    page.reload()
    r = row(page, "web")
    expect(r.locator(".sicon.held")).to_have_count(1)  # an update, held back
    expect(r.locator(".sicon")).to_have_attribute("title", re.compile("pinned, so Updock doesn't apply it"))
    expect(r.locator("td.t-act .actions > button").first).to_have_text("Check")
    expect(page.locator("#chips button", has_text="Updates")).to_contain_text("0")
    page.click("#chips button:has-text('Updates')")
    expect(row(page, "web")).to_have_count(0)
    page.click("#chips button:has-text('All')")
    up.pin("web", False)
    page.reload()
    expect(row(page, "web").locator("td.t-act .actions > button").first).to_have_text("Update")


def test_tooltip_on_plain_hover_survives_live_updates(page, up):
    up.pin("web", True)
    page.set_viewport_size({"width": 1600, "height": 700})
    page.reload()
    box = row(page, "web").locator(".pin-badge").bounding_box()
    tip = page.locator("#tip")
    page.mouse.move(box["x"] + 4, box["y"] + 4)  # just the pointer: no click, no focus
    expect(tip).to_have_text("Pinned: scheduled runs only check it")
    page.evaluate("render()")  # a live update replaces the row under the pointer
    expect(tip).to_be_visible()
    page.mouse.move(box["x"] + 4, box["y"] + 200)
    expect(tip).to_be_hidden()
    row(page, "web").locator(".pin-badge").click()  # a tap on a badge shows its tip, not the details
    expect(tip).to_be_visible()
    expect(page.locator("tr.detail")).to_have_count(0)
    up.pin("web", False)


def test_every_policy_setting_has_an_icon(page, up):
    page.set_viewport_size({"width": 1600, "height": 900})
    saved = dict(up.d.ctrs["db"]["Config"]["Labels"])
    up.d.ctrs["db"]["Config"]["Labels"].update({
        "updock.protected": "true", "updock.monitor-only": "true", "updock.allow": "minor",
        "updock.semver": "patch", "updock.tag.exclude": "-rc", "updock.depends-on": "cache",
        "com.docker.compose.depends_on": "web:service_started", "updock.hook.pre-update": "echo hi",
        "updock.hook.pre-update-timeout": "30", "updock.health.restart-after": "3",
        "updock.schedule": "0 2 * * 0", "updock.stop-timeout": "1m", "updock.keep-images": "0"})
    page.reload()
    pol = row(page, "db").locator("td.t-pol .badge")
    expect(pol).to_have_text(["protected", "monitor only", "own schedule", "version policy · minor",
                              "follows tags · patch", "tag rules", "depends on", "hooks",
                              "health settings", "stop timeout · 60s", "old images · all"])
    expect(pol.locator("svg")).to_have_count(11)
    tip = page.locator("#tip")
    for word, text in [("depends on", "Depends on: cache, web"), ("hooks", "Lifecycle hooks: pre-update"),
                       ("health settings", "restart after 3 failed checks"),
                       ("follows tags", "up to a patch step"), ("tag rules", "exclude -rc")]:
        pol.filter(has_text=word).hover()
        expect(tip).to_contain_text(text)
    expect(row(page, "db").locator("td.t-name .badge", has_text="protected")).to_have_count(0)
    up.d.ctrs["db"]["Config"]["Labels"] = saved


def test_project_policy_and_updated_columns(page, up):
    page.set_viewport_size({"width": 1600, "height": 900})
    up.d.ctrs["web"]["Config"]["Labels"].update({"updock.stop-timeout": "45", "updock.keep-images": "3"})
    up.pin("web", True)
    up.state["web"]["last_update"] = time.time() - 3 * 86400
    page.reload()
    r = row(page, "web")
    expect(r.locator("td.t-proj")).to_have_text("shop")
    expect(r.locator("td.t-pol .badge")).to_have_text(["pinned", "depends on", "stop timeout · 45s", "old images · 3"])
    expect(r.locator("td.t-name .badge", has_text="pinned")).to_have_count(0)  # moved out of the name
    pin = r.locator("td.t-pol .badge.pin-badge")
    expect(pin.locator("svg")).to_have_count(1)  # an icon; the word is for screen readers
    expect(pin).to_have_attribute("data-tip", "Pinned: scheduled runs only check it")
    tip = page.locator("#tip")
    expect(tip).to_be_hidden()
    pin.hover()
    expect(tip).to_have_text("Pinned: scheduled runs only check it")
    page.mouse.move(0, 0)
    expect(tip).to_be_hidden()
    r.locator("td.t-pol .badge", has_text="stop timeout").focus()  # keyboard users get it too
    expect(tip).to_have_text("Stop timeout: Docker waits 45s before killing it (updock.stop-timeout label)")
    expect(r.locator("td.t-upd")).to_have_text("3d ago")
    expect(row(page, "db").locator("td.t-pol")).to_have_text("—")
    page.check("#group")  # grouped: the project column is redundant
    expect(page.locator("th.h-proj")).to_be_hidden()
    page.uncheck("#group")
    expect(page.locator("th.h-proj")).to_be_visible()
    page.set_viewport_size({"width": 1280, "height": 900})
    expect(page.locator("th.h-proj")).to_be_hidden()  # narrower: project goes first
    expect(page.locator("th.h-pol")).to_be_visible()
    up.pin("web", False)


def test_version_opens_whats_new_and_menu_opens_build_info(page):
    page.click("#ver")
    wn = page.locator("#wn-dlg")
    expect(wn).to_be_visible()
    expect(page.locator("#wn-title")).to_have_text("What's new")
    wn.get_by_role("button", name="Got it").click()
    expect(wn).to_be_hidden()
    page.click("header button.more")
    page.get_by_role("button", name="Build info…").click()
    dlg = page.locator("#bdlg")
    expect(dlg).to_be_visible()
    expect(dlg.locator("#blist")).to_contain_text("Server started")
    expect(dlg.locator("#blist")).to_contain_text("Python")
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
    page.focus("#ver")
    page.keyboard.press("Enter")
    expect(wn).to_be_visible()


def test_project_groups_collapse_and_expand(page):
    page.check("#group")
    head = page.locator("tr.grp", has_text="shop").locator("button.gtoggle")
    expect(head).to_have_attribute("aria-expanded", "true")
    expect(row(page, "web")).to_be_visible()
    head.click()
    expect(row(page, "web")).to_have_count(0)
    expect(row(page, "db")).to_have_count(0)
    expect(row(page, "private")).to_be_visible()  # other groups stay open
    page.reload()  # remembered
    expect(row(page, "web")).to_have_count(0)
    page.click("#gexpand")
    expect(row(page, "web")).to_be_visible()
    page.click("#gcollapse")
    expect(page.locator("tr.row")).to_have_count(0)
    expect(page.locator("tr.grp")).to_have_count(2)


def test_cooldown_needs_confirmation_and_password(page, up, monkeypatch):
    from datetime import datetime, timedelta

    from app import main
    fresh = (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    monkeypatch.setattr(up.registry, "remote_info", lambda ref, platform=None: {
        "id": "new", "digest": "sha256:newer", "tags": [], "version": "2.0.0",
        "revision": None, "created": fresh})
    up.cooldown = 86400
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    up.check_only("web")
    ctx = page.context
    ctx.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})  # admin:s3cret
    page.reload()
    r = row(page, "web")
    expect(r.locator(".sicon.cool")).to_have_attribute("title", re.compile("in cooldown until"))
    r.get_by_role("button", name="Update…").click()
    dlg = page.locator("#cdlg")
    expect(dlg).to_contain_text("2 hours ago")
    page.fill("#cpass", "wrong")
    page.click("#cgo")
    expect(page.locator("#cmsg")).to_contain_text("Use the Updock sign-in password")
    assert up.d.ctrs["web"]["Image"] != "sha256:new"
    page.fill("#cpass", "s3cret")
    page.click("#cgo")
    expect(dlg).to_be_hidden()
    expect(r).to_contain_text("updated", timeout=10000)
    assert up.d.ctrs["web"]["Image"] == "sha256:new"


def test_major_update_needs_approval(page, up, monkeypatch):
    from app import main
    monkeypatch.setattr(up.registry, "remote_info", lambda ref, platform=None: {
        "id": "new", "digest": "sha256:newer", "tags": [], "version": "9.0.0",
        "revision": None, "created": None})
    monkeypatch.setattr(up, "allow", "minor")
    monkeypatch.setattr(up, "approval_info", lambda name, ctr: None if up.state[name].get("approved") else {
        "from": "1.0.0", "to": "9.0.0", "level": "major", "allow": "minor", "key": "sha256:newer",
        "message": "1.0.0 -> 9.0.0 is a major update; only minor updates are applied without approval"})
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    up.check_only("web")
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.reload()
    r = row(page, "web")
    expect(r.locator(".sicon.flag")).to_have_attribute("title", re.compile("needs approval"))
    r.get_by_role("button", name="Approve…").click()
    dlg = page.locator("#cdlg")
    expect(dlg).to_contain_text("major update")
    expect(page.locator("#cgo")).to_have_text("Approve & update")
    page.fill("#cpass", "s3cret")
    page.click("#cgo")
    expect(dlg).to_be_hidden()
    expect(r).to_contain_text("updated", timeout=10000)


def test_delete_container_needs_name_and_password(page, up, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.reload()
    row(page, "web").locator("button.more").click()
    menu_item(page, "Delete container…").click()
    dlg = page.locator("#ddlg")
    expect(dlg).to_contain_text('Compose project "shop"')
    expect(page.locator("#dgo")).to_be_disabled()
    page.fill("#dname", "web")
    expect(page.locator("#dgo")).to_be_enabled()
    page.fill("#dpass", "nope")
    page.click("#dgo")
    expect(page.locator("#dmsg")).to_contain_text("Use the Updock sign-in password")
    assert "web" in up.d.ctrs
    page.fill("#dpass", "s3cret")
    page.click("#dgo")
    expect(dlg).to_be_hidden()
    expect(row(page, "web")).to_have_count(0, timeout=10000)
    assert "web" not in up.d.ctrs


def test_logs_newest_first(page, up):
    import logging
    up._log("first message", container="db", event="check")
    up._log("second message", container="db", event="check")
    up._log("third message", container="db", event="check")
    page.goto(page.url.split("#")[0] + "#logs")
    msgs = page.locator("#logs .le .m")
    expect(msgs.first).to_have_text("third message")
    texts = msgs.all_text_contents()
    assert texts.index("third message") < texts.index("second message") < texts.index("first message")
    up._log("fourth message", logging.WARNING, "db", "check")  # live: arrives on top
    expect(msgs.first).to_have_text("fourth message", timeout=5000)


def test_whats_new_after_upgrade(page, monkeypatch, tmp_path):
    import json

    from app import main
    f = tmp_path / "changelog.json"
    f.write_text(json.dumps({"repository": "me/updock", "releases": [
        {"version": "0.8.0", "date": "2026-11-24", "internal": 3, "sections": [
            {"type": "feat", "title": "Features", "items": [{"text": "richer HTML emails (#62)", "sha": "6444ddf"}]}]},
        {"version": "0.7.0", "date": "2026-11-23", "internal": 0, "sections": [
            {"type": "fix", "title": "Bug fixes", "items": [{"text": "stop autofill", "sha": "abc"}]}]},
        {"version": "0.6.0", "date": "2026-11-22", "internal": 0, "sections": []}]}))
    monkeypatch.setattr(main, "CHANGELOG", f)
    monkeypatch.setattr(main, "VERSION", "0.8.0")
    page.evaluate("localStorage.removeItem('updock.seenVersion')")
    page.reload()  # first visit: remembered, no dialog
    page.wait_for_function("localStorage.getItem('updock.seenVersion') === '0.8.0'")
    expect(page.locator("#wn-dlg")).to_have_count(0)
    page.evaluate("localStorage.setItem('updock.seenVersion', '0.6.0')")
    page.reload()  # upgraded from 0.6.0
    dlg = page.locator("#wn-dlg")
    expect(dlg).to_be_visible()
    expect(page.locator("#wn-title")).to_have_text("What's new since v0.6.0")
    expect(dlg).to_contain_text("richer HTML emails")
    expect(dlg).to_contain_text("stop autofill")
    expect(dlg).not_to_contain_text("v0.6.0 2026")
    expect(dlg.locator("a[href='https://github.com/me/updock/pull/62']")).to_be_visible()
    expect(dlg).to_contain_text("+ 3 internal changes")
    page.get_by_role("button", name="Got it").click()
    page.reload()  # seen now: no dialog again
    page.wait_for_function("localStorage.getItem('updock.seenVersion') === '0.8.0'")
    expect(page.locator("#wn-dlg")).to_have_count(0)
    page.click("header button.more")
    page.get_by_role("button", name="What's new…").click()
    expect(page.locator("#wn-title")).to_have_text("What's new")


def test_select_rows_and_check_selected(page, up):
    for name in ("web", "db"):
        row(page, name).locator("input.sel").check()
    expect(page.locator("#selbar")).to_be_visible()
    expect(page.locator("#selcount")).to_have_text("2 selected")
    page.get_by_role("button", name="Check selected").click()
    expect(page.locator("#runbar")).to_contain_text("finished", timeout=10000)
    expect(page.locator("#runbar")).to_contain_text("2 containers")
    assert up.state["web"]["job"] == "update-available" and up.state["db"]["job"] == "up-to-date"
    assert "job" not in up.state.get("private", {})
    expect(page.locator("#selbar")).to_be_hidden()


def test_select_all_shown(page):
    page.fill("#q", "web")
    page.locator("#selall").check()
    expect(page.locator("#selcount")).to_have_text("1 selected")
    page.get_by_role("button", name="Clear selection").click()
    expect(page.locator("#selbar")).to_be_hidden()


def test_protected_container(page, up):
    up.d.ctrs["db"]["Config"]["Labels"]["updock.protected"] = "true"
    page.reload()
    expect(row(page, "db")).to_contain_text("protected")
    expect(row(page, "db").get_by_role("button", name="Check")).to_be_visible()
    row(page, "db").locator("button.more").click()
    expect(page.locator("#menu").get_by_role("button", name=re.compile(r"^Update (now|\(pull)"))).to_be_disabled()
    page.keyboard.press("Escape")


def test_health_tab(page, up, monkeypatch):
    from app import main
    from app.health import HealthMonitor
    hm = HealthMonitor(up.d, up, main.NOTIFIER, interval=60)
    hm.state["web"] = {"status": "unhealthy", "failures": 4, "restarts": 1, "notified": True,
                       "since": 0, "gave_up": False}
    hm._record("web", "unhealthy", restart=True, note="restarted after 4 failed healthchecks")
    monkeypatch.setattr(main, "HEALTH", hm)
    page.reload()
    expect(row(page, "web")).to_contain_text("unhealthy")
    page.get_by_role("link", name="Health").click()
    expect(page.locator("#health-now")).to_contain_text("web")
    expect(page.locator("#health-hist")).to_contain_text("restarted after 4 failed healthchecks")
    expect(page.locator("#health-sum")).to_contain_text("every 1m")


def test_self_update_section(page, up, monkeypatch):
    from app import main
    from app.selfupdate import SelfUpdater
    monkeypatch.setattr(main, "SELF", SelfUpdater(up.d, up, main.NOTIFIER, allowed=True,
                                                  self_ref="nope"))
    page.goto(page.url.split("#")[0] + "#about")
    expect(page.locator("#self-sec")).to_be_visible()
    expect(page.locator("#self-info")).to_contain_text("set UPDOCK_SELF")
    expect(page.locator("#self-go")).to_be_hidden()


def _cooldown(up, monkeypatch, created):
    monkeypatch.setattr(up.registry, "remote_info", lambda ref, platform=None: {
        "id": "new", "digest": "sha256:newer", "tags": [], "version": "2.0.0",
        "revision": None, "created": created})
    up.cooldown = 86400
    up.check_only("web")


def test_cooldown_shown_on_row_detail_and_filter(page, up, monkeypatch):
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    page.reload()
    r = row(page, "web")
    expect(r.locator(".cool-badge")).to_have_text(re.compile(r"^cooldown · 21h 5\dm left$"))
    expect(r.locator(".cool-badge svg")).to_have_count(1)
    expect(r.locator(".cool-badge")).to_have_attribute(
        "data-tip", re.compile("applied by the first scheduled run after"))
    r.click()
    expect(page.locator("tr.detail .cool-note")).to_contain_text(
        re.compile(r"in 24h cooldown · applied by the first scheduled run after .*\(21h 5\dm left\)"))
    page.locator("#chips").get_by_role("button", name=re.compile("^Cooldown")).click()
    expect(page.locator("#rows tr.row")).to_have_count(1)
    expect(page.locator("#chips .chip.on .n")).to_have_text("1")
    page.locator("#chips").get_by_role("button", name=re.compile("^All")).click()


def test_cooldown_with_unread_details(page, up, monkeypatch):
    def fail(ref, platform=None):
        raise RuntimeError("rate-limited by lscr.io")
    monkeypatch.setattr(up.registry, "remote_info", fail)
    up.cooldown = 86400
    up.check_only("web")
    page.reload()
    row(page, "web").click()
    d = page.locator("tr.detail")
    expect(d.locator(".img.newer .v")).to_have_text("version not read yet")
    expect(d.locator(".cool-note")).to_contain_text("from when it was first seen: its details couldn't be read")
    expect(d.locator(".cool-note")).to_contain_text("applied by the first scheduled run after")


def test_cooldown_check_only_and_no_build_date(page, up, monkeypatch):
    from app import main
    _cooldown(up, monkeypatch, None)
    page.reload()
    r = row(page, "web")
    expect(r.locator(".cool-badge")).to_have_text(re.compile(r"^cooldown · 23h 5\dm left$"))  # from first seen
    r.click()
    expect(page.locator("tr.detail .cool-note")).to_contain_text("from when it was first seen: no usable build date")
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    monkeypatch.setattr(main, "AUTO_UPDATE", False)
    page.reload()
    row(page, "web").click()
    expect(page.locator("tr.detail .cool-note")).to_contain_text(
        "scheduled runs only check this container, so update it yourself")


def test_version_cell_blue_clock_in_cooldown(page, up, monkeypatch):
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    page.reload()
    r = row(page, "web")
    expect(r.locator(".ver.cool .new")).to_have_text("◷ 2.0.0")
    expect(r.locator(".msg")).to_have_count(0)  # no stale "applying after … (in …)" text


def test_update_selected_in_cooldown(page, up, monkeypatch):
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    page.reload()
    for name in ("web", "db"):
        row(page, name).locator("input.sel").check()
    page.get_by_role("button", name="Update selected").click()
    dlg = page.locator("#cdlg")
    expect(dlg).to_contain_text("1 of 2 selected containers are in their cooldown")
    expect(dlg).to_contain_text("web (21h")
    expect(page.locator("#cother")).to_have_text("Update the other 1")
    page.locator("#cgo").click()  # Update all 2 (skip cooldown); no password set
    expect(dlg).to_be_hidden()
    expect(row(page, "web")).to_contain_text("updated", timeout=10000)
    assert up.d.ctrs["web"]["Image"] == "sha256:new"


def test_update_selected_others_only(page, up, monkeypatch):
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    page.reload()
    for name in ("web", "db"):
        row(page, name).locator("input.sel").check()
    page.get_by_role("button", name="Update selected").click()
    page.locator("#cother").click()
    expect(page.locator("#runbar")).to_contain_text("finished", timeout=10000)
    assert up.d.ctrs["web"]["Image"] != "sha256:new"
    assert up.state["db"]["job"] == "up-to-date"


def test_about_get_in_touch(page):
    page.goto(page.url.split("#")[0] + "#about")
    sec = page.locator("#contact")
    expect(sec.get_by_role("heading", name="Get in Touch")).to_be_visible()
    expect(sec).to_contain_text("Explore active projects & developer credentials.")
    title = page.locator("#featuredTitle")
    first = title.inner_text()
    count = page.locator("#featuredCount")
    expect(count).to_have_text(re.compile(r"^\d+ / \d+$"))
    sec.get_by_role("button", name="Next project").click()
    expect(title).not_to_have_text(first)
    sec.get_by_role("button", name="Previous project").click()
    expect(title).to_have_text(first)
    expect(page.locator("#featuredLink")).to_have_attribute("href", f"https://github.com/dwightmulcahy/{first}")
    expect(sec.get_by_role("link", name="dWiGhT.Codes@gmail.com")).to_have_attribute(
        "href", "mailto:dWiGhT.Codes@gmail.com")
    expect(sec.get_by_role("link", name="Container Images")).to_have_attribute(
        "href", "https://github.com/dwightmulcahy/updock/pkgs/container/updock")


def test_settings_tab_edits_the_env_file(page, up, monkeypatch, tmp_path):
    from app import main
    envf = tmp_path / "updock.env"
    envf.write_text("UPDOCK_CLEANUP=true\nEXEC=0\n")
    monkeypatch.setattr(main, "ENV_FILE", str(envf))
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    monkeypatch.setattr(main.SELF, "container", lambda: {"Id": "self"})
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.goto(page.url.split("#")[0] + "#settings")
    page.fill("#set-pass", "wrong")
    page.get_by_role("button", name="Unlock").click()
    expect(page.locator("#set-msg")).to_have_text("wrong admin password")
    page.fill("#set-pass", "s3cret")
    page.get_by_role("button", name="Unlock").click()
    expect(page.locator("#set-form")).to_be_visible()
    expect(page.locator("#set-save")).to_be_disabled()
    page.select_option("#set-UPDOCK_ALLOW", "minor")
    page.fill("#set-UPDOCK_SCHEDULE", "99 * * * *")
    expect(page.locator("#set-save")).to_have_text("Save 2 changes")
    page.locator("#set-save").click()
    expect(page.locator("#set-err-UPDOCK_SCHEDULE")).to_contain_text("invalid")
    assert envf.read_text() == "UPDOCK_CLEANUP=true\nEXEC=0\n"
    page.fill("#set-UPDOCK_SCHEDULE", "0 4 * * *")
    page.locator("#set-save").click()
    expect(page.locator("#set-status")).to_have_text("Saved UPDOCK_ALLOW, UPDOCK_SCHEDULE. Restart Updock to apply.")
    expect(page.locator("#set-restart")).to_be_visible()
    saved = envf.read_text()
    assert "UPDOCK_ALLOW=minor\n" in saved and 'UPDOCK_SCHEDULE="0 4 * * *"\n' in saved
    expect(page.locator("#set-save")).to_be_disabled()
    page.get_by_role("button", name="Lock").click()
    expect(page.locator("#set-form")).to_be_hidden()
    expect(page.locator("#set-unlock")).to_be_visible()


def test_settings_tab_explains_how_to_enable_it(page, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "ENV_FILE", "")
    page.goto(page.url.split("#")[0] + "#settings")
    expect(page.locator("#set-why")).to_contain_text("UPDOCK_ENV_FILE is not set")
    expect(page.locator("#set-why pre")).to_contain_text("UPDOCK_ENV_FILE: /config/updock.env")
    expect(page.locator("#set-unlock")).to_be_hidden()


def test_admin_can_exempt_a_container_from_the_cooldown(page, up, monkeypatch):
    from datetime import datetime, timedelta

    from app import main
    fresh = (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    monkeypatch.setattr(up.registry, "remote_info", lambda ref, platform=None: {
        "id": "new", "digest": "sha256:newer", "tags": [], "version": "2.0.0", "revision": None, "created": fresh})
    up.cooldown = 86400
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    up.check_only("web")
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.reload()
    r = row(page, "web")
    expect(r.locator(".sicon.cool")).to_be_visible()
    r.locator("button.more").click()
    menu_item(page, "No cooldown for this container…").click()
    expect(page.locator("#ctitle")).to_have_text("No cooldown for web?")
    page.fill("#cpass", "wrong")
    page.click("#cgo")
    expect(page.locator("#cmsg")).to_contain_text("Wrong password")
    page.fill("#cpass", "s3cret")
    page.click("#cgo")
    expect(page.locator("#cdlg")).to_be_hidden()
    expect(r.locator(".badge", has_text="no cooldown")).to_be_visible()
    expect(r.locator(".badge.flame-badge svg")).to_have_count(1)
    expect(r.locator(".sicon.cool")).to_have_count(0)
    assert up.state["web"]["skip_cooldown"] is True
    r.locator("button.more").click()
    menu_item(page, "Use the cooldown again").click()
    expect(r.locator(".badge", has_text="no cooldown")).to_have_count(0)
    expect(r.locator(".sicon.cool")).to_be_visible()


def test_admin_sets_a_per_container_schedule(page, up, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.reload()
    r = row(page, "web")
    r.locator("button.more").click()
    menu_item(page, "Schedule…").click()
    expect(page.locator("#schcurrent")).to_have_text("Uses the global schedule.")
    page.fill("#schcron", "61 * * * *")
    page.fill("#schpass", "s3cret")
    page.click("#schgo")
    expect(page.locator("#schmsg")).to_contain_text("invalid cron expression")
    page.fill("#schcron", "0 2 * * 0")
    page.click("#schgo")
    expect(page.locator("#schdlg")).to_be_hidden()
    badge = r.locator(".badge", has_text="own schedule")
    expect(badge).to_have_attribute("data-tip", re.compile(r"cron 0 2 \* \* 0 \(set in the UI\)"))
    assert up.state["web"]["schedule_override"] == "0 2 * * 0"
    r.locator("button.more").click()
    menu_item(page, "Schedule…").click()
    expect(page.locator("#schcron")).to_have_value("0 2 * * 0")
    page.fill("#schcron", "")
    page.fill("#schpass", "s3cret")
    page.click("#schgo")
    expect(badge).to_have_count(0)


def test_admin_sets_a_stop_timeout(page, up, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.reload()
    r = row(page, "web")
    r.locator("button.more").click()
    menu_item(page, "Stop timeout…").click()
    expect(page.locator("#setcurrent")).to_contain_text("container's own stop timeout")
    page.fill("#setval", "2h")
    page.fill("#setpass", "s3cret")
    page.click("#setgo")
    expect(page.locator("#setmsg")).to_contain_text("over 60 minutes")
    page.fill("#setval", "2m")
    page.click("#setgo")
    expect(page.locator("#setdlg")).to_be_hidden()
    assert up.state["web"]["stop_timeout_override"] == 120
    r.click()
    expect(page.locator("tr.detail")).to_contain_text("stop timeout 120s (set in the UI)")
    r.locator("button.more").click()
    menu_item(page, "Stop timeout…").click()
    expect(page.locator("#setval")).to_have_value("120")


def test_admin_sets_image_retention(page, up, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "UI_PASS", "s3cret")
    page.context.set_extra_http_headers({"Authorization": "Basic YWRtaW46czNjcmV0"})
    page.reload()
    r = row(page, "web")
    r.locator("button.more").click()
    menu_item(page, "Old images…").click()
    expect(page.locator("#setcurrent")).to_contain_text("the replaced image is removed after an update")
    page.fill("#setval", "many")
    page.fill("#setpass", "s3cret")
    page.click("#setgo")
    expect(page.locator("#setmsg")).to_contain_text("whole number")
    page.fill("#setval", "3")
    page.click("#setgo")
    expect(page.locator("#setdlg")).to_be_hidden()
    assert up.state["web"]["keep_images_override"] == 3
    r.click()
    expect(page.locator("tr.detail")).to_contain_text("keeps its 3 newest images (set in the UI)")


def test_about_lists_notification_urls(page, monkeypatch):
    from app import main
    from app.notify import Notifier
    n = Notifier.from_env({"UPDOCK_NOTIFY_URLS": "ntfys://ntfy.lan/updock discord://12/tok?events=error bogus://x"},
                          threaded=False)
    monkeypatch.setattr(main, "NOTIFIER", n)
    page.goto(page.url.split("#")[0] + "#about")
    about = page.locator("#tab-about")
    expect(about).to_contain_text("ntfys://ntfy.lan/updock, discord://12/••• (error)")
    expect(about).to_contain_text("Ignored URLs")
    expect(about).not_to_contain_text("tok?")


def _updock_summary(monkeypatch, **kw):
    from app import main
    data = {"version": "0.11.1", "update_available": True, "latest": "0.12.0",
            "notes": "https://github.com/dwightmulcahy/updock/releases/tag/v0.12.0",
            "last_check": 1, "allowed": False, **kw}
    monkeypatch.setattr(main.SELF, "summary", lambda: data)


def test_badge_shows_newer_updock_and_command(page, monkeypatch):
    _updock_summary(monkeypatch)
    page.reload()
    badge = page.locator("#ver")
    expect(badge).to_have_class(re.compile("has-update"))
    expect(badge).to_have_attribute("title", re.compile(r"Updock v0\.12\.0 is available \(you run v0\.11\.1\)"))
    badge.click()
    dlg = page.locator("#udlg")
    expect(dlg).to_be_visible()
    expect(page.locator("#utitle")).to_have_text("Updock v0.12.0 is available")
    expect(page.locator("#utext")).to_contain_text("You're running v0.11.1.")
    expect(page.locator("#utext a")).to_have_attribute("href", re.compile("releases/tag/v0.12.0"))
    expect(page.locator("#ucode")).to_have_text("docker compose pull && docker compose up -d")
    expect(page.locator("#ugo")).to_be_hidden()
    expect(page.locator("#wn-dlg")).to_have_count(0)  # What's new didn't open instead
    page.get_by_role("button", name="Recent changes").click()
    expect(dlg).to_be_hidden()


def test_badge_offers_self_update_when_allowed(page, monkeypatch):
    _updock_summary(monkeypatch, allowed=True, notes=None)
    page.reload()
    page.locator("#ver").press("Enter")
    expect(page.locator("#utext")).not_to_contain_text("Release notes")
    expect(page.locator("#ucmd")).to_be_hidden()
    page.locator("#ugo").click()
    expect(page.locator("#sdlg")).to_be_visible()


class FakeSelf:
    """Plays a self-update: started, helper running, then `end` (a result or a new version)."""
    def __init__(self, end):
        self.started, self.end, self.allowed = None, end, True

    def summary(self):
        return {"version": "0.17.1", "update_available": True, "latest": "0.18.0", "notes": None,
                "last_check": 1, "allowed": True}

    def preflight(self):
        return {}

    def start_safely(self):
        self.started = time.time()
        return "updock-self-update"

    def status(self):
        age = time.time() - self.started if self.started else -1
        from app import main
        base = {"allowed": True, "found": True, "version": main.VERSION, "error": None,
                "in_progress": True, "result": None, "image": "updock:latest", "update_available": True}
        if age >= 2.5:
            base["result"] = {"status": "running", "started": self.started}
        if age >= 6:
            base.update(self.end(base))
        return base


def _start_self_update(page, monkeypatch, end):
    from app import main
    monkeypatch.setattr(main, "SELF", FakeSelf(end))
    page.reload()
    page.locator("#ver").press("Enter")
    page.locator("#ugo").click()
    page.click("#sgo")


def test_self_update_shows_progress_and_failure(page, monkeypatch):
    _start_self_update(page, monkeypatch, lambda b: {"result": {
        "status": "rolled-back", "started": time.time() - 6, "error": "healthcheck failed"}})
    steps = page.locator("#ssteps li")
    expect(steps).to_have_count(4)
    expect(page.locator("#ssteps li.now")).to_contain_text("Pulling the new image")
    expect(page.locator("#ssteps li.now")).to_contain_text("Handing over", timeout=8000)
    expect(page.locator("#ssteps li.fail")).to_contain_text("Waiting for the new Updock", timeout=8000)
    expect(page.locator("#smsg")).to_have_text("Rolled back: healthcheck failed")
    expect(page.locator("#sgo")).to_be_hidden()
    expect(page.locator("#sclose")).to_have_text("Close")


def test_self_update_reloads_when_the_new_version_answers(page, monkeypatch):
    page.evaluate("window.__before = 1")
    _start_self_update(page, monkeypatch, lambda b: {"version": "0.18.0", "in_progress": False})
    expect(page.locator("#sclose")).to_have_text("Close (it keeps going)")
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if page.evaluate("window.__before") is None:
                break
        except Exception:
            pass
        time.sleep(0.2)
    assert page.evaluate("window.__before") is None  # the page reloaded


def test_badge_opens_whats_new_when_current(page, monkeypatch):
    _updock_summary(monkeypatch, update_available=False, latest=None)
    page.reload()
    expect(page.locator("#ver")).not_to_have_class(re.compile("has-update"))
    expect(page.locator("#ver")).to_have_attribute("title", "What's new")
    page.locator("#ver").click()
    expect(page.locator("#udlg")).to_be_hidden()
    expect(page.locator("#wn-dlg")).to_be_visible()


def test_page_reloads_when_updock_was_upgraded(page, monkeypatch):
    import time

    from app import main
    page.evaluate("() => { window.__before_upgrade = true; }")
    monkeypatch.setattr(main, "VERSION", "9.9.9")
    page.evaluate("() => refresh()")  # the next refresh sees the new version
    for _ in range(50):
        try:
            if page.evaluate("() => window.__before_upgrade === undefined"):
                break
        except Exception:  # the page is navigating
            pass
        time.sleep(0.2)
    else:
        raise AssertionError("the page did not reload")
    expect(page.locator("#ver")).to_have_text("v9.9.9")


def test_updates_chip_leaves_out_cooldown(page, up, monkeypatch):
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    page.reload()
    chips = page.locator("#chips")
    expect(chips.get_by_role("button", name=re.compile("^Updates")).locator(".n")).to_have_text("0")
    expect(chips.get_by_role("button", name=re.compile("^Cooldown")).locator(".n")).to_have_text("1")
    chips.get_by_role("button", name=re.compile("^Updates")).click()
    expect(page.locator("#rows tr.row")).to_have_count(0)
    chips.get_by_role("button", name=re.compile("^All")).click()
    page.locator("#group").check()
    meta = page.locator(".gmeta").filter(has_text="in cooldown")
    expect(meta).to_have_count(1)
    expect(meta).not_to_contain_text("update available")
    expect(meta.locator(".g-cool")).to_have_text("1 in cooldown")
    up.pin("web", True)  # pinned: counted as pinned, not as a cooldown
    page.reload()
    shop = page.locator(".gmeta").filter(has_text="1 pinned")
    expect(shop).to_have_count(1)
    expect(shop).not_to_contain_text("in cooldown")
    up.pin("web", False)
    page.locator("#group").uncheck()


def test_check_banner_counts_cooldowns(page, up, monkeypatch):
    from datetime import datetime, timedelta
    _cooldown(up, monkeypatch, (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    up.d.ctrs.pop("private")  # needs a login: a problem would take the banner's button
    page.reload()
    page.locator("#btn-check-all").click()
    bar = page.locator("#runbar")
    expect(bar).to_contain_text("finished", timeout=10000)
    expect(bar).to_contain_text("1 in cooldown")
    expect(bar).not_to_contain_text("update available")
    bar.get_by_role("button", name="Show cooldowns").click()
    expect(page.locator("#chips .chip.on")).to_contain_text("Cooldown")
    expect(page.locator("#rows tr.row")).to_have_count(1)
