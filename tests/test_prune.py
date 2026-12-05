"""Prune unused images (UI button, API, UPDOCK_PRUNE after scheduled runs)."""
import pytest
from conftest import IMG_CFG, OLD_IMG, make_ctr

from app.docker_api import DockerError
from app.updater import Updater


@pytest.fixture
def u(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    fake.add(make_ctr())  # web runs OLD_IMG
    for k, (iid, extra) in enumerate({
            "sha256:a1": {"RepoDigests": ["test/app@sha256:1"]},
            "sha256:a2": {"RepoDigests": ["test/app@sha256:2"]},
            "sha256:x": {}, "sha256:stopped": {}}.items()):
        fake.images[iid] = {"Id": iid, "Config": IMG_CFG, "Created": 100 - k, "Size": 1000, **extra}
    fake.tags["other/tool:1"] = "sha256:x"
    fake.tags["<none>:<none>"] = "sha256:a2"  # how older Docker lists an untagged image
    fake.add(make_ctr(name="off", cid="o" * 64, image_id="sha256:stopped", State={"Running": False}))
    return Updater(fake)


def test_preview_and_prune(u, fake):
    assert u.prune_preview() == {"images": 3, "size": 3000}  # a1, a2, x; web/off images are used
    assert u.prune_unused() == {"removed": 3, "freed": 3000, "failed": 0}
    assert set(fake.images) == {OLD_IMG, "sha256:stopped"} and "other/tool:1" not in fake.tags
    assert u.logs[-1]["msg"] == "pruned 3 unused image(s), 3.0 KB freed"


def test_keeps_what_retention_keeps(u, fake):
    fake.ctrs["web"]["Config"]["Labels"]["updock.keep-images"] = "2"
    assert {i["Id"] for i in u.unused_images()} == {"sha256:a2", "sha256:x"}  # a1 = newest older
    fake.ctrs["web"]["Config"]["Labels"]["updock.keep-images"] = "0"
    assert {i["Id"] for i in u.unused_images()} == {"sha256:x"}  # keep all of test/app


def test_failures_are_counted_and_busy_refused(u, fake):
    real = fake.remove_image

    def remove(ref):
        if ref == "sha256:a1":
            raise DockerError(409, "image has dependent child images")
        if ref == "sha256:x":
            raise DockerError(404, "gone")  # untagging already removed it
        return real(ref)
    fake.remove_image = remove
    out = u.prune_unused()
    assert out == {"removed": 2, "freed": 2000, "failed": 1}
    assert any("could not remove unused image a1" in e["msg"] for e in u.logs)
    assert u.logs[-1]["msg"].endswith("; 1 could not be removed")
    with u.locks["web"]:
        with pytest.raises(RuntimeError, match="being updated"):
            u.prune_unused()
