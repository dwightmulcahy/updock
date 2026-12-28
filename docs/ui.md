# The UI

![Updock UI](ui.png)

- One row per container: name, state and image; **version** shows running → newer (`2.4.1 → 2.5.0`, ✓ when current; tag or build date when the image has no version label; "version not read yet" when the registry wouldn't give the new image's details; its cooldown then counts from when Updock first saw it); **status** with the reason when something needs attention.
- The button does the next useful thing: **Update** when a newer image exists, **Add login** when a registry refused access, otherwise **Check**. Everything else (update now, recreate, versions, pin, logs, release notes) is in the **⋯** menu.
- Click a row for full details: running and latest image (ID, digest, revision, build date, release notes), last check/update, why it's excluded or pinned, and the full message. A pinned or monitor-only container with a newer image shows it (version arrow, purple ↑ status icon) but isn't offered as an update: its button is **Check**, and it isn't counted under **Updates** or **Cooldown** or in a run's "updates available". **⋯ → Update now** still applies it by hand.
- **Check all** / **Update all** show a progress banner (`Checking containers 3 of 12 · bazarr · 0:14`) with the remaining containers marked **queued**, then a summary (`Check finished in 14s · 12 containers: 2 update available, 10 up to date`) with a shortcut to the problems or updates. Only one run at a time.
- An update shows its steps live — Pull (with download %), Stop, Start, Health check (with time left), Clean up — and how long it has been running.
- Tick the boxes in front of rows (or the header box for every row shown) to **Check selected** / **Update selected**: the same rules as **Update all** (dependencies first, cooldown, pinned / monitor-only / protected containers only checked), shown in the same progress banner. API: `POST /api/selected/check` or `/update` with `{"names": ["web", "db"]}`.
  If some of them are in their cooldown, **Update selected** says which ones and offers **Update the other N** or **Update all (skip cooldown)**, which asks for the admin password when one is set, as **Update…** does for one container.
- Search by name or image, filter (**Updates**: updates you can apply now; **Cooldown**: newer images still waiting out their [cooldown](how-it-works.md); **Problems**, **Running**, **Stopped**, **Excluded**, with counts; project headers count updates and cooldowns separately) and sort (needs attention first, name, last checked, recently updated); the choice is remembered. Narrow screens drop the "checked" column.

The header has these tabs: **Containers** (the table), **Logs** (filterable live log, newest first, full height), **Health** (only with the [health monitor](how-it-works.md#health-monitor) on), **Settings** ([below](#settings)) and **About** (version, Docker engine, the settings in effect, and [self-update](how-it-works.md#self-update) when enabled; `GET /api/about`). The tab is kept in the URL (`#logs`, `#health`, `#about`).

After Updock itself is upgraded, the UI shows **What's new since vX** once per browser: the features, fixes and breaking changes of every release in between, with links to the PRs (also any time by clicking the version next to the logo, or **⋯ → What's new…**; while a newer Updock is out the version shows a ↑ and opens [how to update](how-it-works.md#self-update) instead; it is the same dialog as password-lab's, `app/static/whats-new.js`. **⋯ → Build info…** shows the version, commit, build date, Python and platform, with **Copy** for bug reports). The notes are bundled into the image at release time (`scripts/build_changelog.py` → `app/changelog.json`, `GET /api/changelog?all=1`), so no internet access is needed; development builds have none.

The UI follows the system light/dark setting; **⋯ → Theme** switches between auto, light and dark (remembered per browser). Columns: **Container** (status, name, state badges such as cooldown (snowflake icon with the time left) and unhealthy, and the image), **Project** (Compose project; hidden while grouping by project and on screens narrower than 1400 px), **Policy** (per-container settings, each explained in a tooltip on hover, keyboard focus or tap: pinned (pin), protected (lock), monitor only (eye), own schedule (calendar), no cooldown (flame), version policy (shield + level), follows version tags (arrow + level), tag rules (tag), depends on (link), lifecycle hooks (lightning bolt), health settings (heart), stop timeout (stopwatch + seconds), old images kept (layers + count)), **Version**, **Updated** (when Updock last updated it; hidden below 1150 px) and **Checked** (hidden below 900 px). On phones the table turns into stacked cards. (policy badges get a line of their own) Each row's **⋯** menu keeps the everyday actions on top (Check now, Update, Versions…, Roll back) and the rest in three sections that open in place: **Container** (start, stop, restart, pause, recreate, delete), **Update settings** (pin, cooldown, version policy, schedule, stop timeout, old images) and **Logs & details** (Docker logs, inspect, Updock's log, release notes).

**Group by project** (toolbar) groups containers by Compose project. Each project has **Check** and **Update** buttons that run just that project, dependencies first (`depends_on`), with the same rules as **Update all** (cooldown, pinned/monitor-only, health checks), except that the project's stopped containers are included too (you picked the project by hand; **Check all** / **Update all** skip stopped containers unless `UPDOCK_INCLUDE_STOPPED=true`). A project of a single container is shown as just its row, with no header to expand; projects come first (by name), then those single rows (in the chosen sort order), then containers that aren't in a Compose project. Project headers count updates available, containers in cooldown, pinned ones (a pinned container counts only as pinned) and stopped ones, and a project whose containers are all stopped is dimmed like its rows. API: `POST /api/projects/{project}/check` or `/update`.

## Settings

The **Settings** tab edits Updock's `UPDOCK_*` settings (and `TZ`), grouped like this page, with each setting's default and help. Every value is checked before anything is written (a bad cron expression, window, duration, size, time zone or choice is refused and shown next to the field), so a typo can't stop Updock from starting. Secrets (`UPDOCK_PASSWORD`, `UPDOCK_API_TOKEN`, `UPDOCK_SMTP_PASSWORD`) stay in their secret files and aren't shown.

It needs the admin password (`UPDOCK_PASSWORD`; an API token also works) to open and to save, even when the UI itself has no login, and it needs your env file mounted read-write:

```yaml
    volumes:
      - /share/Data/config/updock/updock.env:/config/updock.env
    environment:
      UPDOCK_ENV_FILE: /config/updock.env
```

Saving edits the file in place: comments, order and other containers' keys (the socket proxy's `EXEC`, `LOG_LEVEL` …) are kept, a cleared field removes the line (back to the default), and new keys are added at the end. Changes apply when Updock restarts (**Restart Updock now**, or restart the container). Compose reads `env_file` only when it creates a container, so Updock itself takes the keys you saved here from the file at startup; keys you never edited here keep Compose's usual order (`environment:` over the env file). Each save is logged with the names of the changed settings. API: `GET /api/settings`, `POST /api/settings/open`, `/save` (`{"values": {"UPDOCK_ALLOW": "minor", "UPDOCK_URL": null}}`) and `/restart`, each with `{"password": "…"}`.

## Logging

Every action is logged with its level, container and event type (`check`, `pull`, `update`, `recreate`, `deploy`, `rollback`, `cleanup`, `run`, `error`, …). The **Logs** panel in the UI filters by minimum level, container, event and free text (with highlighting), can pause live updates, expands to full height, and downloads the current view as `.log` or `.json`. Each container row has a **Logs** button that filters to it. Unexpected errors include a collapsible traceback.

The same entries go to stdout (`docker logs updock`) as text or JSON lines.
