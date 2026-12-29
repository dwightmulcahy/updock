# Home Assistant

Updock can show every container in [Home Assistant](https://www.home-assistant.io/) as a native **update** entity (the same kind Home Assistant uses for its own add-ons and device firmware), through the MQTT integration's discovery. You need an MQTT broker (for example the Mosquitto add-on) and Home Assistant's [MQTT integration](https://www.home-assistant.io/integrations/mqtt/) set up with discovery on (the default).

```dotenv
UPDOCK_MQTT_URL=mqtt://updock:secret@homeassistant.lan:1883
# or TLS:   mqtts://updock:secret@broker.lan:8883
# or a secret file: UPDOCK_MQTT_URL_FILE=/run/secrets/updock_mqtt_url
UPDOCK_INSTANCE=nas          # names the device "Updock (nas)"; keep it stable
UPDOCK_MQTT_INSTALL=false    # true = allow Home Assistant's Install button
```

Restart Updock; within a few seconds Home Assistant shows a device **Updock (nas)** with:

| Entity | What it is |
|---|---|
| `update.updock_nas_<container>` (one per container) | Installed and latest version (the resolved version for `:latest` images; a rebuilt image with the same version shows as "… (new image)"), the image as title, a link to the release notes, and live progress while Updock pulls the image |
| `sensor.updock_nas_updates` | How many containers have an update Updock would apply (pinned and monitor-only ones don't count) |
| `button.updock_nas_check_all` | Runs **Check all** |

Everything is unavailable in Home Assistant while Updock is down (an MQTT last-will message). Entities of deleted containers are removed. When Home Assistant restarts, Updock publishes everything again.

## Install from Home Assistant

Off by default: with `UPDOCK_MQTT_INSTALL=true`, update entities get an **Install** button (and automations can call `update.install`). Install runs with the rules of a **scheduled run**: the cooldown, the version policy and approval for bigger version steps still apply, so an unattended automation can't push an update Updock wouldn't apply on its own. Pinned, monitor-only, protected and excluded containers never get an Install button; their entities still show that an update exists.

Install commands are remote triggers: give Updock its own broker user, and restrict with the broker's ACLs who may publish to `updock/#`.

## Settings

| Setting | Default | |
|---|---|---|
| `UPDOCK_MQTT_URL` | empty (off) | `mqtt[s]://[user[:password]@]host[:port]`; ports default to 1883 / 8883. A secret: use `UPDOCK_MQTT_URL_FILE` |
| `UPDOCK_MQTT_INSTALL` | `false` | Allow Install (see above) |
| `UPDOCK_MQTT_TOPIC` | `updock` | Base topic: state on `updock/<instance>/<container>/state`, commands on `…/install` and `updock/<instance>/check_all`, availability on `updock/<instance>/status` |
| `UPDOCK_MQTT_DISCOVERY_PREFIX` | `homeassistant` | Home Assistant's discovery prefix, if you changed it |
| `UPDOCK_INSTANCE` | `updock` | Device name and topic part; set it per host when several Updocks share one broker |

The **About** tab shows whether Updock is connected to the broker and how many entities it publishes.
