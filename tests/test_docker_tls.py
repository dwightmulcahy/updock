"""DOCKER_TLS_VERIFY / DOCKER_TLS / DOCKER_CERT_PATH: a remote Docker daemon over TLS."""
import http.server
import ssl
import subprocess
import threading

import pytest

from app import docker_api
from app.docker_api import Docker, docker_host_label, docker_tls


def _openssl(*args, cwd):
    subprocess.run(["openssl", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    """A CA, a server cert for 127.0.0.1 and a client cert, as `dockerd --tlsverify` uses."""
    d = tmp_path_factory.mktemp("certs")
    _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca-key.pem", "-out", "ca.pem",
             "-days", "2", "-subj", "/CN=test-ca", cwd=d)
    for name, ext in (("server", "subjectAltName=IP:127.0.0.1"), ("client", "extendedKeyUsage=clientAuth")):
        _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}-key.pem", "-out", f"{name}.csr",
                 "-subj", f"/CN={name}", cwd=d)
        (d / f"{name}.ext").write_text(ext + "\n")
        _openssl("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca-key.pem",
                 "-CAcreateserial", "-out", f"{name}.pem", "-days", "2", "-extfile", f"{name}.ext", cwd=d)
    client = d / "client"
    client.mkdir()
    for src, dst in (("ca.pem", "ca.pem"), ("client.pem", "cert.pem"), ("client-key.pem", "key.pem")):
        (client / dst).write_bytes((d / src).read_bytes())
    return d


@pytest.fixture(scope="module")
def daemon(certs):
    """An HTTPS server that, like dockerd --tlsverify, requires a client cert from the CA."""
    class Ping(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Ping)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certs / "server.pem", certs / "server-key.pem")
    ctx.load_verify_locations(certs / "ca.pem")
    ctx.verify_mode = ssl.CERT_REQUIRED
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"tcp://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_verify_with_client_cert_talks_to_the_daemon(certs, daemon, monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", daemon)
    monkeypatch.setenv("DOCKER_TLS_VERIFY", "1")
    monkeypatch.setenv("DOCKER_CERT_PATH", str(certs / "client"))
    d = Docker()
    assert str(d.c.base_url).startswith("https://127.0.0.1:") and d.ping()


def test_without_tls_settings_it_is_plain_http(monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://socket-proxy:2375")
    for k in ("DOCKER_TLS_VERIFY", "DOCKER_TLS"):
        monkeypatch.delenv(k, raising=False)
    assert str(Docker().c.base_url) == "http://socket-proxy:2375"
    assert docker_tls({"DOCKER_TLS_VERIFY": "0"}) is None and docker_tls({"DOCKER_TLS": "false"}) is None


def test_tls_without_verify_skips_the_server_check(certs, tmp_path):
    (tmp_path / "cert.pem").write_bytes((certs / "client" / "cert.pem").read_bytes())
    (tmp_path / "key.pem").write_bytes((certs / "client" / "key.pem").read_bytes())
    ctx = docker_tls({"DOCKER_TLS": "1", "DOCKER_CERT_PATH": str(tmp_path)})
    assert ctx.verify_mode == ssl.CERT_NONE and not ctx.check_hostname
    bare = docker_tls({"DOCKER_TLS": "1", "DOCKER_CERT_PATH": str(tmp_path / "none")})
    assert bare.verify_mode == ssl.CERT_NONE  # no client cert at all is fine too


def test_clear_errors(certs, tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="ca.pem is missing"):
        docker_tls({"DOCKER_TLS_VERIFY": "1", "DOCKER_CERT_PATH": str(tmp_path)})
    (tmp_path / "ca.pem").write_bytes((certs / "ca.pem").read_bytes())
    (tmp_path / "cert.pem").write_text("not a certificate")
    with pytest.raises(ValueError, match="can't use the client certificate"):
        docker_tls({"DOCKER_TLS_VERIFY": "1", "DOCKER_CERT_PATH": str(tmp_path)})
    monkeypatch.setattr(docker_api.os.path, "expanduser", lambda p: str(tmp_path / "home") if p == "~/.docker" else p)
    with pytest.raises(ValueError, match=r"home/ca.pem is missing"):
        docker_tls({"DOCKER_TLS_VERIFY": "yes"})  # DOCKER_CERT_PATH defaults to ~/.docker


def test_host_label():
    assert docker_host_label({}) == "unix:///var/run/docker.sock"
    assert docker_host_label({"DOCKER_HOST": "tcp://u:pw@nas:2376", "DOCKER_TLS_VERIFY": "1"}) == "tcp+tls://nas:2376"
    assert docker_host_label({"DOCKER_HOST": "tcp://proxy:2375"}) == "tcp://proxy:2375"
    assert docker_host_label({"DOCKER_HOST": "unix"}) == "unix://unix"


def test_startup_stops_on_a_bad_tls_setting(monkeypatch, tmp_path, caplog):
    from app import main
    monkeypatch.setenv("DOCKER_HOST", "tcp://nas:2376")
    monkeypatch.setenv("DOCKER_TLS_VERIFY", "1")
    monkeypatch.setenv("DOCKER_CERT_PATH", str(tmp_path))
    with pytest.raises(SystemExit) as e:
        main._docker()
    assert e.value.code == 2 and "Docker connection: DOCKER_TLS_VERIFY is set" in caplog.text
