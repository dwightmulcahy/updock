<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-dark.svg">
    <img src="docs/brand/logo.svg" alt="Updock" height="64">
  </picture>
</h1>

[![CI](https://github.com/dwightmulcahy/updock/actions/workflows/ci.yml/badge.svg)](https://github.com/dwightmulcahy/updock/actions/workflows/ci.yml)
[![Release](https://github.com/dwightmulcahy/updock/actions/workflows/release.yml/badge.svg)](https://github.com/dwightmulcahy/updock/actions/workflows/release.yml)
[![codecov](https://codecov.io/gh/dwightmulcahy/updock/graph/badge.svg)](https://codecov.io/gh/dwightmulcahy/updock)
[![GitHub release](https://img.shields.io/github/v/release/dwightmulcahy/updock?sort=semver)](https://github.com/dwightmulcahy/updock/releases/latest)
[![Dependabot](https://img.shields.io/badge/dependabot-enabled-025e8c?logo=dependabot)](.github/dependabot.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Self-hosted auto-updater for Docker containers, with a web UI to check, update or recreate any container on demand: a maintained alternative to Watchtower, in the same space as WUD and Tugtainer.

![Updock UI](docs/ui.png)

## Features

- **Safe updates**: digest checks without pulling, health-checked recreates, automatic rollback,
  Compose-aware ordering and `depends_on` restarts ([how it works](docs/how-it-works.md)).
- **Control what moves**: semver tag following with regex include/exclude/transform, approval for bigger version steps, image cooldown,
  pin / monitor-only / protected containers, maintenance windows, per-container schedules, stop timeouts and image retention
  ([configuration](docs/configuration.md)).
- **Web UI**: live progress, per-container versions, start/stop/restart, Docker logs and inspect, release-note links, logs and a health tab ([UI](docs/ui.md)).
- **Lifecycle hooks, health monitor and self-update** ([how it works](docs/how-it-works.md)).
- **Drop-in for Watchtower**: reads its labels and `WATCHTOWER_*` settings, run-once mode with a JSON summary
  and exit code, no-pull mode, 6-field cron, remote Docker hosts over TLS
  ([switching from Watchtower](docs/watchtower.md), [remote host](docs/remote-host.md)).
- **Notifications** by email, ntfy, Gotify, Discord, Slack, Mattermost, Telegram, Pushover, Matrix,
  webhooks or any Apprise service, with your own message templates; Prometheus metrics and a dashboard summary API
  ([notifications](docs/notifications.md), [API](docs/api.md)); Home Assistant update entities over
  MQTT ([Home Assistant](docs/home-assistant.md)).
- **Hardened**: read-only root filesystem, socket-proxy support, file-based secrets, cosign signature checks
  ([security](docs/security.md)).

## How it compares

What Updock does, next to [Watchtower](https://github.com/containrrr/watchtower) (archived in December 2025; the community fork [nicholas-fedor/watchtower](https://github.com/nicholas-fedor/watchtower) carries it on), [What's Up Docker (WUD)](https://github.com/getwud/wud) and [Tugtainer](https://github.com/Quenary/tugtainer). Only features Updock has are listed.

✅ yes · ◐ partly · — no · ? not confirmed in that project's docs

| Feature | Updock | Watchtower | WUD | Tugtainer |
|---|:-:|:-:|:-:|:-:|
| **Updating** | | | | |
| Scheduled check / update (cron or interval) | ✅ | ✅ | ✅ | ✅ |
| Run once and exit (cron job / CI), with exit code | ✅ | ✅ | ? | ? |
| Per-container check-only vs auto-update | ✅ | ✅ | ✅ | ✅ |
| Per-container schedules | ✅ | — | ◐ | — |
| Digest watch for mutable tags (`latest`) | ✅ | ✅ | ✅ | ✅ |
| Semver tag following | ✅ | — | ✅ | — |
| Regex tag include / exclude / transform | ✅ | — | ✅ | — |
| Compose `depends_on` / linked containers | ✅ | ◐ | ? | ✅ |
| Include / revive stopped containers | ✅ | ✅ | ? | — |
| Scopes (several instances per host) | ✅ | ✅ | ? | — |
| Self-update | ✅ | ✅ | ? | ✅ |
| Update by image via API (CI webhook) | ✅ | ✅ | ✅ | ? |
| No-pull mode (update from locally built images) | ✅ | ✅ | ? | ? |
| Remote Docker host over TLS | ✅ | ✅ | ✅ | ? |
| Reads Watchtower labels and settings | ✅ | ✅ | — | ? |
| **Safety** | | | | |
| Health-checked update + automatic rollback | ✅ | — | — | ? |
| Image cooldown (minimum age) | ✅ | — | — | — |
| Approval for bigger version steps | ✅ | — | — | — |
| Cosign signature checks | ✅ | — | — | — |
| Maintenance window | ✅ | — | — | — |
| Disk space guard | ✅ | — | — | — |
| Stop timeout (global default + per container) | ✅ | ◐ | — | — |
| Lifecycle hooks | ✅ | ✅ | ◐ | ✅ |
| Health monitor (restart unhealthy containers) | ✅ | — | — | ✅ |
| Socket-proxy support | ✅ | ? | ? | ✅ |
| **Images** | | | | |
| Old image cleanup after update | ✅ | ✅ | ? | ✅ |
| Per-container image retention (keep N) | ✅ | — | — | — |
| Prune unused images (manual + scheduled) | ✅ | — | ? | ✅ |
| **UI and integrations** | | | | |
| Web UI | ✅ | — | ✅ | ✅ |
| Rollback / deploy any version from the UI | ✅ | — | — | ? |
| Start / stop / restart / pause from the UI | ✅ | — | — | ✅ |
| Container logs and inspect viewer | ✅ | — | — | ✅ |
| REST API | ✅ | ◐ | ✅ | ✅ |
| Many notification channels + Apprise | ✅ | ✅ | ✅ | ✅ |
| Custom notification templates | ✅ | ✅ | ✅ | ? |
| Prometheus metrics | ✅ | ✅ | ✅ | ? |
| Home Assistant update entities (MQTT discovery) | ✅ | — | ✅ | — |

Spotted a mistake? Open an issue.

## Quick start

```bash
cp .env.example .env
./scripts/init-secrets.sh     # random UI password + API token in ./secrets (prints the login)
docker compose up -d --build
curl http://localhost:8080/health
# UI: http://localhost:8080
```

Published image: `ghcr.io/dwightmulcahy/updock`, for `linux/amd64`, `linux/arm64` and `linux/arm/v7` (32-bit Raspberry Pi OS, older ARM NAS boxes).

To run the published image without building: `docker compose -f compose.image.yaml pull && docker compose -f compose.image.yaml up -d`

Both Compose files run with a read-only root filesystem, all capabilities
dropped, `no-new-privileges`, bounded memory/PIDs, an init process, a graceful
shutdown window, and rotated JSON logs. The process runs as root inside the
container only so it can reach the mounted Docker socket.

> [!WARNING]
> Access to the Docker socket is equivalent to root on the host. Always set
> `UPDOCK_PASSWORD` and don't expose port 8080 publicly.

For a [socket proxy](docs/socket-proxy.md) in front of the Docker socket, see [security](docs/security.md).

## Documentation

| Topic | |
|---|---|
| [How it works](docs/how-it-works.md) | Update flow, rollback, Compose, hooks, health monitor, self-update, cooldown, versions, semver, approvals |
| [Configuration](docs/configuration.md) | Every `UPDOCK_*` variable, choosing containers, private registries |
| [The UI](docs/ui.md) | Containers table, tabs, logs |
| [API and monitoring](docs/api.md) | Endpoints, API token, SSE, Prometheus, dashboard summary |
| [Notifications](docs/notifications.md) | Email, ntfy, Gotify, Discord, Slack, Telegram, Pushover, Matrix, webhooks, Apprise API |
| [Home Assistant](docs/home-assistant.md) | Every container as an update entity over MQTT discovery, with optional Install |
| [Remote Docker host](docs/remote-host.md) | Manage a daemon on another machine over TLS (`DOCKER_HOST`, `DOCKER_TLS_VERIFY`, `DOCKER_CERT_PATH`) |
| [Switching from Watchtower](docs/watchtower.md) | Watchtower's labels and `WATCHTOWER_*` settings are read as Updock's |
| [Security](docs/security.md) | Socket proxy, browser protection, secrets, reverse-proxy sign-in, cosign |
| [Socket proxy guide](docs/socket-proxy.md) | Step-by-step setup and troubleshooting |
| [Development](docs/development.md) | Tests, dependency locks, releasing |

## License

[MIT](LICENSE)
