# Switching from Watchtower

Updock reads Watchtower's container labels and `WATCHTOWER_*` settings, so an existing setup keeps working: replace the `containrrr/watchtower` service with Updock and keep the labels. Updock's own labels and `UPDOCK_*` settings always win over the Watchtower ones. At startup Updock logs each Watchtower setting it used and, per label, how many containers carry it (`config` events). `UPDOCK_WATCHTOWER_COMPAT=false` turns all of this off.

## Labels

| Watchtower label | Read as |
|---|---|
| `com.centurylinklabs.watchtower.enable` | `updock.enable` |
| `com.centurylinklabs.watchtower.monitor-only` | `updock.monitor-only` |
| `com.centurylinklabs.watchtower.scope` | `updock.scope` |
| `com.centurylinklabs.watchtower.depends-on` | `updock.depends-on` |
| `com.centurylinklabs.watchtower.no-pull` | `updock.no-pull` |
| `com.centurylinklabs.watchtower.lifecycle.pre-check` / `post-check` / `pre-update` / `post-update` | `updock.hook.pre-check` / … (with `UPDOCK_HOOKS=true` or `WATCHTOWER_LIFECYCLE_HOOKS=true`) |
| `com.centurylinklabs.watchtower.lifecycle.<hook>-timeout` (minutes; `0` = none) | `updock.hook.<hook>-timeout` (`5` → `5m`; `0` → `24h`) |

The mapping is only in Updock's view: a recreated container keeps exactly its own labels. A `pre-update` hook exiting 75 skips the update, as in Watchtower.

## Settings

| Watchtower | Used as (when not set) |
|---|---|
| `WATCHTOWER_SCHEDULE` (6-field cron, seconds first) | `UPDOCK_SCHEDULE` |
| `WATCHTOWER_POLL_INTERVAL` | `UPDOCK_INTERVAL` |
| `WATCHTOWER_CLEANUP` | `UPDOCK_CLEANUP` |
| `WATCHTOWER_LABEL_ENABLE` | `UPDOCK_LABEL_ENABLE` |
| `WATCHTOWER_MONITOR_ONLY` | `UPDOCK_AUTO_UPDATE` (inverted) |
| `WATCHTOWER_SCOPE` | `UPDOCK_SCOPE` |
| `WATCHTOWER_NO_PULL` | `UPDOCK_NO_PULL` |
| `WATCHTOWER_RUN_ONCE` | `UPDOCK_RUN_ONCE` |
| `WATCHTOWER_TIMEOUT` (stop timeout) | `UPDOCK_STOP_TIMEOUT` |
| `WATCHTOWER_INCLUDE_STOPPED` / `WATCHTOWER_REVIVE_STOPPED` | `UPDOCK_INCLUDE_STOPPED` / `UPDOCK_REVIVE_STOPPED` |
| `WATCHTOWER_LIFECYCLE_HOOKS` | `UPDOCK_HOOKS` |
| `WATCHTOWER_DISABLE_CONTAINERS` | `UPDOCK_EXCLUDE` |
| `WATCHTOWER_NOTIFICATION_URL` (shoutrrr URLs) | `UPDOCK_NOTIFY_URLS` (the [supported services](notifications.md), shoutrrr spellings included) |
| `WATCHTOWER_NOTIFICATION_EMAIL_SERVER`, `_SERVER_PORT`, `_SERVER_USER`, `_SERVER_PASSWORD`, `_FROM`, `_TO` | `UPDOCK_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM`, `_TO` |

`DOCKER_HOST`, `DOCKER_TLS_VERIFY` and `DOCKER_CERT_PATH` are the same names in both (see [Remote Docker host](remote-host.md)). Settings without an equivalent (`WATCHTOWER_HTTP_API_*`, `WATCHTOWER_ROLLING_RESTART`, notification templates in Go syntax, …) are ignored; Updock has its own [API](api.md) and [templates](notifications.md).

Once everything is moved over, renaming the labels to `updock.*` and the settings to `UPDOCK_*` makes the setup independent of this layer.
