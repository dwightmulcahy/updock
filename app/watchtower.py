"""Watchtower compatibility: read com.centurylinklabs.watchtower.* labels and WATCHTOWER_*
settings, so a Watchtower setup keeps working after switching. Updock's own labels and
settings always win. UPDOCK_WATCHTOWER_COMPAT=false turns it off."""
import re

PREFIX = "com.centurylinklabs.watchtower."
HOOKS = ("pre-check", "post-check", "pre-update", "post-update")
LABELS = {PREFIX + k: "updock." + k for k in ("enable", "monitor-only", "scope", "depends-on",
                                              "no-pull")}
LABELS.update({f"{PREFIX}lifecycle.{h}": f"updock.hook.{h}" for h in HOOKS})
TIMEOUTS = {f"{PREFIX}lifecycle.{h}-timeout": f"updock.hook.{h}-timeout" for h in HOOKS}

_NOT = lambda v: "false" if str(v).strip().lower() in ("1", "true", "yes", "on") else "true"
# WATCHTOWER_* -> (UPDOCK_*, convert)
SETTINGS = {
    "WATCHTOWER_SCHEDULE": ("UPDOCK_SCHEDULE", None),
    "WATCHTOWER_POLL_INTERVAL": ("UPDOCK_INTERVAL", None),
    "WATCHTOWER_CLEANUP": ("UPDOCK_CLEANUP", None),
    "WATCHTOWER_LABEL_ENABLE": ("UPDOCK_LABEL_ENABLE", None),
    "WATCHTOWER_MONITOR_ONLY": ("UPDOCK_AUTO_UPDATE", _NOT),
    "WATCHTOWER_SCOPE": ("UPDOCK_SCOPE", None),
    "WATCHTOWER_NO_PULL": ("UPDOCK_NO_PULL", None),
    "WATCHTOWER_RUN_ONCE": ("UPDOCK_RUN_ONCE", None),
    "WATCHTOWER_TIMEOUT": ("UPDOCK_STOP_TIMEOUT", None),
    "WATCHTOWER_INCLUDE_STOPPED": ("UPDOCK_INCLUDE_STOPPED", None),
    "WATCHTOWER_REVIVE_STOPPED": ("UPDOCK_REVIVE_STOPPED", None),
    "WATCHTOWER_LIFECYCLE_HOOKS": ("UPDOCK_HOOKS", None),
    "WATCHTOWER_DISABLE_CONTAINERS": ("UPDOCK_EXCLUDE", lambda v: ",".join(re.split(r"[\s,]+", v.strip()))),
    "WATCHTOWER_NOTIFICATION_URL": ("UPDOCK_NOTIFY_URLS", None),
    "WATCHTOWER_NOTIFICATION_EMAIL_SERVER": ("UPDOCK_SMTP_HOST", None),
    "WATCHTOWER_NOTIFICATION_EMAIL_SERVER_PORT": ("UPDOCK_SMTP_PORT", None),
    "WATCHTOWER_NOTIFICATION_EMAIL_SERVER_USER": ("UPDOCK_SMTP_USER", None),
    "WATCHTOWER_NOTIFICATION_EMAIL_SERVER_PASSWORD": ("UPDOCK_SMTP_PASSWORD", None),
    "WATCHTOWER_NOTIFICATION_EMAIL_FROM": ("UPDOCK_SMTP_FROM", None),
    "WATCHTOWER_NOTIFICATION_EMAIL_TO": ("UPDOCK_SMTP_TO", None),
}
SECRET = {"WATCHTOWER_NOTIFICATION_URL", "WATCHTOWER_NOTIFICATION_EMAIL_SERVER_PASSWORD"}


def enabled(env):
    return str(env.get("UPDOCK_WATCHTOWER_COMPAT", "true")).strip().lower() not in ("0", "false", "no", "off")


def apply_env(env):
    """Copy WATCHTOWER_* settings to the UPDOCK_* ones that aren't set, in place.
    Returns [(watchtower name, updock name, shown value)] for the startup log."""
    done = []
    if not enabled(env):
        return done
    for wt, (ud, conv) in SETTINGS.items():
        value = str(env.get(wt, "")).strip()
        if not value or str(env.get(ud, "")).strip():
            continue
        env[ud] = conv(value) if conv else value
        done.append((wt, ud, "***" if wt in SECRET else env[ud]))
    return done


def _minutes(v):
    """Watchtower hook timeouts are whole minutes (0 = none); Updock takes a duration."""
    v = str(v).strip()
    if not v.isdigit():
        return v  # left for Updock to warn about
    return f"{int(v)}m" if int(v) else "24h"


def with_labels(labels):
    """`labels` plus the updock.* equivalents of its Watchtower labels (Updock's own win),
    and the set of keys added."""
    if not labels or not any(k.startswith(PREFIX) for k in labels):
        return labels, set()
    out, added = dict(labels), set()
    for wt, ud in (*LABELS.items(), *TIMEOUTS.items()):
        if wt in labels and ud not in labels:
            out[ud] = _minutes(labels[wt]) if wt in TIMEOUTS else labels[wt]
            added.add(ud)
    return out, added


def without_added(labels):
    """Drop the updock.* labels with_labels would add, so a recreated container carries only
    its own labels (Compose and `docker inspect` don't see Updock's mapping)."""
    if not labels:
        return labels
    out = dict(labels)
    for wt, ud in (*LABELS.items(), *TIMEOUTS.items()):
        if wt in labels and ud in labels and labels[ud] == (
                _minutes(labels[wt]) if wt in TIMEOUTS else labels[wt]):
            out.pop(ud)
    return out


def used_labels(containers):
    """{watchtower label: number of containers} over container list entries."""
    seen = {}
    for c in containers:
        for k in c.get("Labels") or {}:
            if k in LABELS or k in TIMEOUTS:
                seen[k] = seen.get(k, 0) + 1
    return seen
