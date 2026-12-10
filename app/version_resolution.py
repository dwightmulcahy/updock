"""Resolve floating image labels using verified registry tags and GitHub release ancestry."""
import re
import threading
import time
from urllib.parse import quote

import httpx

from .docker_api import split_ref
from .registry import parse_repo
from .semver import parse

STABLE = re.compile(r"^v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
GITHUB_SOURCE = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I)
REVISION = re.compile(r"[0-9a-fA-F]{7,64}")
MAX_TAG_CHECKS = 8
MAX_RELEASES = 8
CACHE_SIZE = 512


def stable(tag):
    match = STABLE.fullmatch(tag or "")
    return tuple(map(int, match.groups())) if match else None


def github_repo(source):
    match = GITHUB_SOURCE.fullmatch(source or "")
    if not match or any(part in (".", "..") for part in match.groups()):
        return None
    return "/".join(quote(part, safe="") for part in match.groups())


def github_get(path, **params):
    # Fixed public host; never forward registry credentials or follow redirects.
    response = httpx.get("https://api.github.com/" + path, params=params,
                         headers={"Accept": "application/vnd.github+json"},
                         timeout=3, follow_redirects=False, trust_env=False)
    response.raise_for_status()
    return response.json()


def release_context(source, revision, get):
    repo = github_repo(source)
    if not repo or not REVISION.fullmatch(revision or ""):
        return {}
    releases = get(f"repos/{repo}/releases", per_page=MAX_RELEASES)
    tags = sorted({r["tag_name"] for r in releases
                   if not r.get("draft") and not r.get("prerelease") and stable(r.get("tag_name"))},
                  key=stable, reverse=True)
    context = {"upstream_release": tags[0]} if tags else {}
    ancestor = successor = None
    for tag in tags:
        comparison = get(f"repos/{repo}/compare/{quote(tag, safe='')}...{revision}", per_page=1)
        status = comparison.get("status")
        ahead, behind = comparison.get("ahead_by"), comparison.get("behind_by")
        if status == "identical":
            return {**context, "version": tag, "version_source": "github-release"}
        if status == "ahead" and isinstance(ahead, int) and ahead > 0:
            if ancestor is None or ahead < ancestor[1]:
                ancestor = (tag, ahead)
        if status == "behind" and isinstance(behind, int) and behind > 0:
            if successor is None or behind < successor[1]:
                successor = (tag, behind)
    if ancestor:
        context.update(ancestor_release=ancestor[0], ancestor_distance=ancestor[1])
    if successor:
        context.update(successor_release=successor[0], successor_distance=successor[1])
    return context


class VersionResolver:
    """Bounded, expiring per-image cache. No network lookups on dashboard requests."""

    def __init__(self, registry, get=github_get, clock=time.monotonic):
        self.registry, self.get, self.clock = registry, get, clock
        self.cache = {}
        self.lock = threading.Lock()

    def resolve(self, info, ref, remote=False):
        if not info or parse(info.get("version")):
            return info
        version = info.get("version")
        revision, source, digest = (info.get(k) for k in ("revision", "source", "digest"))
        # No source/branch metadata: avoid adding expensive registry enumeration to every scan.
        if not (version or revision or source):
            return info
        repo, tag = split_ref(ref)
        if remote and stable(tag):
            return {**info, "version": tag, "version_source": "registry-tag"}
        identity = digest or info.get("id")
        key = (repo, identity, revision, source, version)
        with self.lock:
            cached = self.cache.get(key) if identity else None
        if cached and cached[0] > self.clock():
            return {**info, **cached[1]}
        result = {}
        # Prefer a stable tag already associated with the local image, or a registry
        # tag proven to resolve to the identical manifest digest.
        local_tags = []
        for image in info.get("tags") or []:
            image_repo, image_tag = split_ref(image)
            if stable(image_tag) and parse_repo(image_repo) == parse_repo(repo):
                local_tags.append(image_tag)
        if local_tags:
            result = {"version": max(local_tags, key=stable), "version_source": "local-tag"}
        elif digest and self.registry:
            try:
                tags = sorted({t for t in self.registry.tags(ref) if stable(t)}, key=stable, reverse=True)
                for candidate in tags[:MAX_TAG_CHECKS]:
                    if self.registry.digest(f"{repo}:{candidate}") == digest:
                        result = {"version": candidate, "version_source": "registry-digest"}
                        break
            except Exception:
                # Optional enrichment must never break the ordinary update check.
                pass
        if not result:
            try:
                result = release_context(source, revision, self.get)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                pass
        if identity:
            with self.lock:
                if len(self.cache) >= CACHE_SIZE:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[key] = (self.clock() + (3600 if result.get("version") else 300), result)
        return {**info, **result}
