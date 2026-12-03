"""Per-container schedules: label updock.schedule or set in the UI."""
from datetime import UTC, datetime

import pytest
from conftest import make_ctr

from app.updater import Updater


@pytest.fixture
def u(fake):
    fake.add(make_ctr())
    return Updater(fake)


def test_label_ui_and_invalid_label(u, fake):
    labels = fake.ctrs["web"]["Config"]["Labels"]
    assert u.schedule_info("web", labels) is None
    labels["updock.schedule"] = " 0 2 * * 0 "
    assert u.schedule_info("web", labels) == {"cron": "0 2 * * 0", "source": "label", "next": None}
    u.own_next["web"] = ("0 2 * * 0", 123.0)
    assert u.schedule_info("web", labels)["next"] == 123.0
    assert u.set_schedule("web", "@daily") == {"cron": "@daily", "source": "gui", "next": None}
    assert u.logs[-1]["msg"] == "own schedule set to '@daily'" and "web" not in u.own_next
    assert u.set_schedule("web", "") == {"cron": "0 2 * * 0", "source": "label", "next": None}
    assert u.logs[-1]["msg"] == "own schedule cleared"
    with pytest.raises(ValueError):
        u.set_schedule("web", "61 * * * *")
    labels["updock.schedule"] = "nonsense"
    assert u.schedule_info("web", labels) is None
    assert u.schedule_info("web", labels) is None
    bad = [e["msg"] for e in u.logs if "invalid updock.schedule='nonsense'" in e["msg"]]
    assert len(bad) == 1 and bad[0].endswith("; using the global schedule")


def test_own_schedules_and_global_run_skips_them(u, fake):
    db = make_ctr(name="db", cid="d" * 64)
    fake.add(db)
    fake.ctrs["db"]["Config"]["Labels"]["updock.schedule"] = "0 3 * * *"
    own = u.own_schedules()
    assert list(own) == ["db"] and own["db"][0]["cron"] == "0 3 * * *"
    checked = []
    u.check_only = lambda name, scheduled=False: checked.append(name)
    u.run_all(update=False, skip_own_schedule=True)
    assert checked == ["web"]
    checked.clear()
    u.run_all(update=False)
    assert sorted(checked) == ["db", "web"]
    assert {r["name"]: r["schedule"] for r in u.list()}["db"]["source"] == "label"


def test_own_schedule_tick(monkeypatch):
    from unittest.mock import MagicMock

    from app import main
    up = MagicMock()
    up.own_next = {"gone": ("x", 1)}
    labels = {}
    up.own_schedules.return_value = {"db": ({"cron": "0 3 * * *"}, labels)}
    up.monitor_only.return_value = False
    monkeypatch.setattr(main, "up", up)
    monkeypatch.setattr(main, "TZ", UTC)
    monkeypatch.setattr(main, "AUTO_UPDATE", True)
    t0 = datetime(2026, 12, 2, 2, 0, tzinfo=UTC).timestamp()
    main.own_schedule_tick(t0)  # first sight: only plans the next run
    assert up.own_next == {"db": ("0 3 * * *", t0 + 3600)}
    main.own_schedule_tick(t0 + 1800)  # not due yet
    up.update.assert_not_called()
    main.own_schedule_tick(t0 + 3600)  # due: updates, plans tomorrow
    up.update.assert_called_once_with("db", scheduled=True)
    assert up.own_next["db"][1] == t0 + 3600 + 86400
    up.monitor_only.return_value = True  # pinned / monitor-only: check only
    main.own_schedule_tick(t0 + 3600 + 86400)
    up.check_only.assert_called_once_with("db", scheduled=True)
    up.own_schedules.return_value = {"db": ({"cron": "0 5 * * *"}, labels)}  # changed: replan
    main.own_schedule_tick(t0 + 2 * 86400)
    assert up.own_next["db"] == ("0 5 * * *", t0 + 2 * 86400 + 3 * 3600)
    assert up.update.call_count == 1


def test_own_scheduler_loop_survives_errors(monkeypatch, caplog):
    from app import main

    class Stop:
        def __init__(self):
            self.n = 0

        def wait(self, _):
            self.n += 1
            return self.n > 2

    monkeypatch.setattr(main, "OWN_STOP", Stop())
    monkeypatch.setattr(main, "own_schedule_tick", lambda now: (_ for _ in ()).throw(RuntimeError("boom")))
    main.own_scheduler()
    assert caplog.text.count("own-schedule run failed: boom") == 2
