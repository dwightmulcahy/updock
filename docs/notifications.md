# Notifications

Updock notifies you by email, by chat and push services configured as URLs, or both. Each target gets one message per scheduled run (manual actions are sent right away), and the **Test notifications** button in the header sends a test to all of them.

## Email

Set `UPDOCK_SMTP_HOST` and `UPDOCK_SMTP_TO` to get emails for updates, rollbacks, failed updates and (in check-only mode) newly available images. Everything that happens during one scheduled run arrives as a single email; manual actions email immediately. "Update available" is sent once per new image, not every run. Use **Test notifications** in the header to check the settings; every send (or failure) is in the logs as a `notify` event.

Emails are HTML (with a plain-text copy for clients that prefer it): one card per event, colour-coded, with the image, old → new version and image ID, when each image was built, the Compose project, how long the update took, whether the old image was removed, the error or rollback reason, and buttons for the release notes and for opening Updock (`UPDOCK_URL`). Runs with several events start with a summary ("2 updated, 1 rolled back"). Update subjects include the new version: `[updock] swafarewatcher: updated to 0.20.0`.

| Var | Default | |
|---|---|---|
| `UPDOCK_SMTP_HOST` | empty | SMTP server; empty disables email |
| `UPDOCK_SMTP_PORT` | `587` | `465` for SSL |
| `UPDOCK_SMTP_SECURITY` | `starttls` | `starttls`, `ssl` or `none` |
| `UPDOCK_SMTP_USER` / `UPDOCK_SMTP_PASSWORD` | empty | Login, if the server needs one |
| `UPDOCK_SMTP_FROM` | user or `updock@<host>` | Sender address |
| `UPDOCK_SMTP_TO` | empty | Recipients, comma-separated |
| `UPDOCK_NOTIFY_EVENTS` | `update,rollback,error,available,approval,disk,unhealthy,healthy,self-update` | Events for email and for URLs without `?events=`. Also: `deploy`, `delete` |
| `UPDOCK_INSTANCE` | host name | Name shown in subjects and titles (handy with several hosts) |
| `UPDOCK_URL` | empty | Link to the UI included in emails and messages |
| `UPDOCK_NOTIFY_URLS` | empty | Chat / push / webhook URLs, see below (`UPDOCK_NOTIFY_URLS_FILE` for a secret file) |
| `UPDOCK_NOTIFY_TITLE` / `UPDOCK_NOTIFY_BODY` / `UPDOCK_NOTIFY_LINE` | empty | Your own wording, see [templates](#templates) |

## Chat, push and webhooks (`UPDOCK_NOTIFY_URLS`)

List one or more URLs, separated by commas, spaces or new lines. They use [Apprise's URL format](https://github.com/caronc/apprise/wiki), so URLs you already use there work as-is; a few Watchtower spellings (`telegram://`, `pushover://`, `mattermost://`, `generic://`) are accepted too.

| Service | URL | Notes |
|---|---|---|
| Webhook (JSON) | `jsons://host/path` (`json://` for plain HTTP) | POSTs the title, a Markdown message and every event with its details. Add headers with `?+X-Token=secret`; `user:pass@` sends basic auth. Works with Home Assistant (`jsons://ha.lan:8123/api/webhook/<id>`), n8n, Node-RED, scripts |
| ntfy | `ntfy://topic` (ntfy.sh), `ntfys://host/topic` (your server) | `?token=tk_…` or `user:pass@` for protected topics; errors get high priority |
| Gotify | `gotifys://host/app_token` | Markdown; priority 8 for failures |
| Discord | `discord://webhook_id/webhook_token` | From the channel's **Integrations → Webhooks** URL |
| Slack | `slack://T…/B…/xxxx` | The three parts of an incoming-webhook URL |
| Mattermost | `mmosts://host/hook_id` | Incoming webhook |
| Telegram | `tgram://bot_token/chat_id` | More chats: `/chat1/chat2` |
| Pushover | `pover://user_key@app_token` | |
| Matrix | `matrixs://access_token@host/#room` | Or `user:password@host`; a room alias (`#room`) or ID (`!abc:server`) |
| **Apprise API** | `apprises://host/config_key` | Everything else: run [Apprise API](https://github.com/caronc/apprise-api) (`caronc/apprise-api`), store your Apprise URLs under a key, and Updock posts there. `?tags=a,b` notifies only those tags |

**Choosing events per URL:** add `?events=` with the events that URL should get, e.g. `discord://…?events=rollback,error,unhealthy`. URLs without it get `UPDOCK_NOTIFY_EVENTS`, as email does.

**Keep tokens out of the env file:** the URLs contain tokens, so prefer a secret file: put the URLs in `./secrets/updock_notify_urls`, add it to the Compose `secrets:` (as `updock_smtp_password` is) and set `UPDOCK_NOTIFY_URLS_FILE=/run/secrets/updock_notify_urls`. Updock never logs a full URL: logs, the About tab and test results show a redacted form such as `discord://1234/•••`.

**What a message looks like** (Markdown services):

```
Updock · nas: 1 rolled back, 2 updated
**db**: rolled back 16
  healthcheck failed
**web**: updated 1.0 → 2.0 (12 s) · [release notes](…)
**cache**: updated 7.2 → 7.4 (5 s)
[Open Updock](https://updock.lan)
```

Sends happen in the background with a 10 s timeout, so a slow or unreachable service never holds up an update; failures are logged as `notify` events and counted in `updock_notify_total{channel,result}`. A URL Updock can't use (unknown service, missing token) is skipped with an error in the log at startup and shown under **Ignored URLs** on the About tab.

## Templates

Replace the built-in wording with your own. Each template is text with `{{placeholders}}`; `\n` starts a new line. Nothing else is evaluated, so a template can't run code.

| Setting | Used for | Placeholders |
|---|---|---|
| `UPDOCK_NOTIFY_TITLE` | the title of chat / push messages **and the email subject** (default `Updock · {{headline}}`, email `[updock] {{headline}}`) | `instance`, `count`, `headline`, `events`, `containers`, `url` |
| `UPDOCK_NOTIFY_BODY` | the message text (not email, which keeps its HTML layout) | the title's, plus `lines` (one per event), `link` (Open Updock) and `default` (the built-in text) |
| `UPDOCK_NOTIFY_LINE` | each event line in the body | `container`, `event` (e.g. `update`), `what` (e.g. `updated`), `from`, `to`, `version`, `image`, `message`, `reason`, `duration`, `notes` (release-notes URL), `default` |

Example:

```dotenv
UPDOCK_NOTIFY_TITLE={{instance}}: {{count}} change(s)
UPDOCK_NOTIFY_LINE={{container}} {{what}} {{from}} → {{to}}
UPDOCK_NOTIFY_BODY={{lines}}\n{{link}}
```

gives `nas: 2 change(s)` and lines like `web updated 1.0 → 2.0`. A placeholder with no value (no version, say) is left empty; values are escaped for the service's markup (Markdown, HTML, Slack), while `lines`, `link` and `default` are inserted as already formatted. An unknown placeholder is logged as a warning at startup and left empty.

**Per URL:** add `title_tpl=`, `body_tpl=` or `line_tpl=` to one URL to override the settings for it alone, URL-encoded (spaces as `%20`, `{{` as `%7B%7B`), e.g. `ntfys://ntfy.lan/updock?title_tpl=%7B%7Bheadline%7D%7D`. In a Compose file, double each `$` if a template contains one.
