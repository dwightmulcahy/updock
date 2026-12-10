"""Floating tags must never masquerade as a verified release."""
from unittest.mock import Mock

import httpx
import pytest

from app.version_resolution import VersionResolver, github_repo, release_context, stable

SOURCE = "https://github.com/Maintainerr/Maintainerr"
REF = "ghcr.io/maintainerr/maintainerr:latest"
RUNNING = "9090821adc04"
LATEST = "26fcb0041c3a"


def image(revision=LATEST, **kwargs):
    return {"version": "main", "source": SOURCE, "revision": revision,
            "digest": "sha256:" + revision, "tags": [], **kwargs}


def github(path, **params):
    if path.endswith("/releases"):
        return [{"tag_name": tag} for tag in ("v3.34.0", "v3.33.0", "v3.32.0")] + [
            {"tag_name": "v4.0.0", "draft": True}, {"tag_name": "v5.0.0", "prerelease": True},
            {"tag_name": "main"}]
    tag, rev = path.split("/compare/")[1].split("...")
    status, ahead, behind = {
        ("v3.34.0", LATEST): ("behind", 0, 1),
        ("v3.33.0", LATEST): ("ahead", 126, 0),
        ("v3.32.0", LATEST): ("ahead", 204, 0),
        ("v3.34.0", RUNNING): ("behind", 0, 128),
        ("v3.33.0", RUNNING): ("behind", 0, 1),
        ("v3.32.0", RUNNING): ("ahead", 77, 0),
    }[tag, rev]
    return {"status": status, "ahead_by": ahead, "behind_by": behind}


@pytest.mark.parametrize("revision,successor,ancestor,distance", [
    (RUNNING, "v3.33.0", "v3.32.0", 77),
    (LATEST, "v3.34.0", "v3.33.0", 126),
])
def test_maintainerr_near_release_is_not_exact(revision, successor, ancestor, distance):
    resolved = VersionResolver(None, get=github).resolve(image(revision), REF)
    assert resolved["version"] == "main"
    assert "version_source" not in resolved
    assert resolved["successor_release"] == successor and resolved["successor_distance"] == 1
    assert resolved["ancestor_release"] == ancestor and resolved["ancestor_distance"] == distance
    assert resolved["upstream_release"] == "v3.34.0"


def test_digest_match_wins():
    registry = Mock()
    registry.tags.return_value = ["latest", "v3.35.0", "v3.34.0", "v3.33.0-rc.1"]
    registry.digest.side_effect = ["sha256:different", image()["digest"]]
    get = Mock()
    resolved = VersionResolver(registry, get=get).resolve(image(), REF)
    assert resolved["version"] == "v3.34.0"
    assert resolved["version_source"] == "registry-digest"
    get.assert_not_called()
    assert registry.digest.call_count == 2


def test_local_tags_must_match_repository():
    get = Mock()
    info = image(tags=["other/app:v99.0.0", "ghcr.io/maintainerr/maintainerr:v3.33.0"])
    resolved = VersionResolver(None, get=get).resolve(info, REF)
    assert resolved["version"] == "v3.33.0" and resolved["version_source"] == "local-tag"
    get.assert_not_called()


def test_exact_release_commit():
    def get(path, **params):
        return [{"tag_name": "v3.34.0"}] if path.endswith("/releases") else {"status": "identical"}
    resolved = VersionResolver(None, get=get).resolve(image(), REF)
    assert resolved["version"] == "v3.34.0" and resolved["version_source"] == "github-release"


def test_remote_version_tag_and_label_priority():
    resolver = VersionResolver(None, get=Mock())
    ref = REF.replace(":latest", ":v3.34.0")
    assert resolver.resolve(image(), ref, remote=True)["version_source"] == "registry-tag"
    assert resolver.resolve(image(version="3.33.1"), ref, remote=True)["version"] == "3.33.1"
    resolver.get.assert_not_called()


def test_cache_expiry_and_digest_identity():
    clock = Mock(return_value=100)
    get = Mock(side_effect=github)
    resolver = VersionResolver(None, get=get, clock=clock)
    resolver.resolve(image(), REF)
    count = get.call_count
    resolver.resolve(image(), REF)
    assert get.call_count == count
    resolver.resolve(image(digest="sha256:another"), REF)
    assert get.call_count == 2 * count
    clock.return_value = 401
    resolver.resolve(image(), REF)
    assert get.call_count == 3 * count


def test_lookup_errors_fail_closed_and_preserve_label():
    registry = Mock()
    registry.tags.side_effect = RuntimeError("registry unavailable")
    get = Mock(side_effect=httpx.ConnectError("offline"))
    assert VersionResolver(registry, get=get).resolve(image(), REF) == image()


@pytest.mark.parametrize("source", [
    "https://github.com.evil.test/o/r", "https://github.com/o/r/extra",
    "https://github.com/o/..", "http://github.com/o/r", "https://github.com/o/r?x=1",
])
def test_source_validation(source):
    get = Mock()
    assert github_repo(source) is None
    assert release_context(source, LATEST, get) == {}
    get.assert_not_called()


def test_invalid_revision_and_empty_metadata():
    get = Mock()
    assert release_context(SOURCE, "main", get) == {}
    assert VersionResolver(None, get=get).resolve({}, REF) == {}
    get.assert_not_called()


@pytest.mark.parametrize("tag", ["main", "v3.34", "v03.34.0", "3.34.0-rc.1", None])
def test_stable_tag_validation(tag):
    assert stable(tag) is None


def test_diverged_release_is_not_assigned():
    def get(path, **params):
        return [{"tag_name": "v3.34.0"}] if path.endswith("/releases") else {"status": "diverged"}
    assert release_context(SOURCE, LATEST, get) == {"upstream_release": "v3.34.0"}
