"""Per-container image retention: label updock.keep-images or set in the UI."""
import pytest
from conftest import IMG_CFG, NEW_IMG, OLD_IMG, make_ctr
from test_updater import publish_new

from app.updater import MAX_KEEP_IMAGES, Updater, parse_keep_images


@pytest.fixture
def u(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    fake.add(make_ctr())
    return Updater(fake)


def add_old(fake, n):
    """n older, untagged images of test/app (as an update leaves them), newest first."""
    ids = [f"sha256:old{k}" for k in range(n)]
    for k, iid in enumerate(ids):
        fake.images[iid] = {"Id": iid, "Config": IMG_CFG, "Created": 100 - k,
                            "RepoDigests": [f"test/app@sha256:d{k}"]}
    return ids


@pytest.mark.parametrize("text,count", [("0", 0), ("1", 1), (" 3 ", 3), (str(MAX_KEEP_IMAGES), MAX_KEEP_IMAGES)])
def test_parse_keep_images(text, count):
    assert parse_keep_images(text) == count


@pytest.mark.parametrize("text", ["", "-1", "two", "1.5", str(MAX_KEEP_IMAGES + 1)])
def test_parse_keep_images_rejects(text):
    with pytest.raises(ValueError):
        parse_keep_images(text)


def test_label_ui_and_invalid_label(u, fake):
    labels = fake.ctrs["web"]["Config"]["Labels"]
    assert u.keep_images_info("web", labels) is None
    labels["updock.keep-images"] = "3"
    assert u.keep_images_info("web", labels) == {"count": 3, "source": "label"}
    assert u.set_keep_images("web", "0") == {"count": 0, "source": "gui"}  # keep all: no prune
    assert u.logs[-1]["msg"] == "keep all image(s)" and "list_images" not in fake.calls
    assert {r["name"]: r for r in u.list()}["web"]["keep_images"]["source"] == "gui"
    assert u.set_keep_images("web", "") == {"count": 3, "source": "label"}
    assert u.logs[-1]["msg"] == "image retention cleared"
    with pytest.raises(ValueError):
        u.set_keep_images("web", "lots")
    labels["updock.keep-images"] = "lots"
    assert u.keep_images_info("web", labels) is None
    assert u.keep_images_info("web", labels) is None
    bad = [e["msg"] for e in u.logs if "invalid updock.keep-images='lots'" in e["msg"]]
    assert len(bad) == 1 and bad[0].endswith("; using UPDOCK_CLEANUP")


def test_update_keeps_the_newest_n(u, fake):
    fake.ctrs["web"]["Config"]["Labels"]["updock.keep-images"] = "3"
    fake.images[OLD_IMG].update(Created=200, RepoDigests=["test/app@sha256:o"])
    old = add_old(fake, 3)
    fake.images["sha256:other"] = {"Id": "sha256:other", "Config": IMG_CFG, "Created": 1,
                                   "RepoDigests": ["other/app@sha256:x"]}
    publish_new(fake)
    sent = []
    u.notifier.notify = lambda *a: sent.append(a)
    u.update("web")
    assert u.state["web"]["job"] == "updated"
    # running NEW_IMG + the 2 newest others (OLD_IMG, old0); old1/old2 removed; other repo untouched
    assert set(fake.images) == {NEW_IMG, OLD_IMG, old[0], "sha256:other"}
    assert any("kept 3 image(s), removed 2 older" in e["msg"] for e in u.logs)
    assert sent[-1][3]["cleanup"] is False  # the replaced image was kept


def test_keep_one_and_keep_all(u, fake):
    labels = fake.ctrs["web"]["Config"]["Labels"]
    labels["updock.keep-images"] = "0"
    fake.images[OLD_IMG]["RepoDigests"] = ["test/app@sha256:o"]
    publish_new(fake)
    u.update("web")
    assert OLD_IMG in fake.images and "list_images" not in fake.calls  # 0 = keep all, even with cleanup on
    u2 = Updater(fake, cleanup=False)
    u2.state["web"]["keep_images_override"] = 1
    fake.images["sha256:newer"] = {"Id": "sha256:newer", "Config": IMG_CFG, "Created": 300}
    fake.tags["test/app:latest"] = "sha256:newer"
    fake.images[NEW_IMG]["RepoDigests"] = ["test/app@sha256:n"]
    u2.update("web")
    assert NEW_IMG not in fake.images and OLD_IMG not in fake.images  # 1 = only the running one
    assert u2._removes_old_image("web", fake.inspect("web")) is True


def test_saving_in_the_ui_prunes_now_and_skips_used_images(u, fake):
    old = add_old(fake, 3)
    fake.add(make_ctr(name="pinned", cid="p" * 64, image_id=old[2]))
    u.set_keep_images("web", "2")
    # running OLD_IMG + old0 kept; old1 removed; old2 kept because "pinned" uses it
    assert set(fake.images) == {OLD_IMG, old[0], old[2]}
    assert any("kept old image old2: used by pinned" in e["msg"] for e in u.logs)
