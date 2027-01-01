"""No-pull mode: UPDOCK_NO_PULL / label updock.no-pull compare with the local image only."""
from unittest.mock import MagicMock

import pytest
from conftest import make_ctr
from test_updater import publish_new

from app.docker_api import DockerError
from app.updater import Updater


@pytest.fixture
def u(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    fake.add(make_ctr())
    reg = MagicMock()
    reg.digest.side_effect = AssertionError("the registry must not be asked")
    return Updater(fake, registry=reg, no_pull=True)


def test_up_to_date_without_registry_or_pull(u, fake):
    u.check_only("web")
    assert u.state["web"]["job"] == "up-to-date" and not hasattr(fake, "pulled")
    assert {r["name"]: r for r in u.list()}["web"]["no_pull"] is True


def test_a_locally_changed_tag_is_applied_without_pulling(u, fake):
    publish_new(fake)  # e.g. `docker build -t test/app:latest .` on the host
    u.check_only("web")
    assert u.state["web"]["job"] == "update-available"
    u.update("web")
    assert u.state["web"]["job"] == "updated" and not hasattr(fake, "pulled")
    assert any("no-pull: local test/app:latest is" in e["msg"] for e in u.logs)


def test_the_tag_gone_locally_is_up_to_date(u, fake, monkeypatch):
    real = fake.image

    def image(ref):
        if ref == "test/app:latest":
            raise DockerError(404, "No such image")
        return real(ref)
    monkeypatch.setattr(fake, "image", image)
    u.check_only("web")
    assert u.state["web"]["job"] == "up-to-date"
    monkeypatch.setattr(fake, "image", MagicMock(side_effect=DockerError(500, "daemon broke")))
    u.check_only("web")
    assert u.state["web"]["job"] == "error"


def test_the_label_overrides_the_setting(u, fake):
    labels = fake.ctrs["web"]["Config"]["Labels"]
    assert u.no_pull_for(labels) is True
    labels["updock.no-pull"] = "false"
    assert u.no_pull_for(labels) is False
    u.no_pull = False
    assert u.no_pull_for({"updock.no-pull": "Yes"}) is True
    assert u.no_pull_for({"updock.no-pull": "maybe"}) is False and u.no_pull_for(None) is False
