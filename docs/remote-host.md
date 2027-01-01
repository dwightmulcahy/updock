# Remote Docker host

Updock normally talks to the Docker socket it's given (`/var/run/docker.sock`, or a [socket proxy](socket-proxy.md)). It can instead manage the containers of a Docker daemon on another machine, as Watchtower's `--host` / `--tlsverify` does: one Updock per daemon.

```dotenv
DOCKER_HOST=tcp://nas.lan:2376
DOCKER_TLS_VERIFY=1            # TLS, and check the daemon's certificate against ca.pem
DOCKER_CERT_PATH=/certs        # ca.pem, cert.pem (client certificate) and key.pem
```

```yaml
    volumes:
      - ./docker-certs:/certs:ro   # no docker.sock mount
```

The settings are the docker CLI's own: `DOCKER_TLS_VERIFY` (any value but empty, `0` or `false`) turns on TLS and checks the daemon against `ca.pem`; `DOCKER_TLS=1` turns on TLS without that check (not recommended). `DOCKER_CERT_PATH` defaults to `~/.docker`; the client certificate (`cert.pem` + `key.pem`) is sent when present, which a daemon started with `--tlsverify` requires. Certificates made with [Docker's guide](https://docs.docker.com/engine/security/protect-access/) work as they are.

Updock stops at startup with a clear message when `ca.pem` is missing or the client certificate can't be used. The **About** tab shows the host as `tcp+tls://nas.lan:2376` (never any credentials).

Without TLS settings a `tcp://` host is plain HTTP: fine for a socket proxy on a private Docker network, not across machines. Never expose an unprotected Docker daemon on a network: it's root on that machine.

## What's different with a remote daemon

- **Self-update** only applies to an Updock container on the daemon it manages, so it's off when Updock runs elsewhere.
- **`updock.health-url`** checks are made from Updock's machine: use a URL that's reachable from there (the host's address and published port), not a container name.
- **Hooks** run inside the containers (through the Docker API), so they work as usual.
- To manage several hosts, run one Updock per host (each with its own `UPDOCK_INSTANCE`, which also names it in notifications and in Home Assistant).
