"""Container logs and inspect, from the row menu."""
from conftest import make_ctr

from app.updater import Updater


def test_logs_and_inspect(fake, monkeypatch):
    monkeypatch.setenv("HOSTNAME", "selfhost")
    ctr = make_ctr()
    ctr["Config"]["Env"] = ["DB_PASSWORD=hunter2", "API_TOKEN=abc", "TZ=UTC", "PATH=/bin", "FLAG"]
    fake.add(ctr)
    u = Updater(fake)
    out = u.container_logs("web", 50)
    assert out["tail"] == 50 and fake.logs_tail == 50 and "hello" in out["text"]
    env = u.container_inspect("web")["Config"]["Env"]
    assert env == ["DB_PASSWORD=•••", "API_TOKEN=•••", "TZ=UTC", "PATH=/bin", "FLAG"]
    assert fake.ctrs["web"]["Config"]["Env"][0] == "DB_PASSWORD=hunter2"  # the container is untouched
    fake.ctrs["web"]["Config"] = None
    assert u.container_inspect("web")["Config"] is None
