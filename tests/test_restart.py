"""Restart the SBC after an upgrade once no calls are up (#111).

T-SVC-2 (ADR-SBC-0016, DES-SBC-0001 section 2.1): restart.py says stale
when the fingerprint differs or is missing, not when the SBC is stopped;
counts busy on any call, ringing call, relay session or unreadable value;
restarts only after two idle reads, and only on a configuration Kamailio
accepts; raises the restart-pending alert at 24 h and every 24 h after.
Plus the configd action, the API endpoint's ACL and the install script.
"""

from __future__ import annotations

import configparser
import fcntl
import fnmatch
import importlib.util
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "src/opnsense/scripts/OPNsense/SBC"
SRC = ROOT / "src/opnsense"

sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("restart", SCRIPTS / "restart.py")
restart = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restart)
live = restart.live

IDLE_RELAY = "sessions created: 4\nactive sessions: 0\nactive streams: 0\n"


# --- Fingerprint -----------------------------------------------------------


@pytest.fixture
def files(tmp_path):
    """A small tree standing in for the rendered files and the programs."""
    cfg = tmp_path / "kamailio.cfg"
    conf = tmp_path / "sbc.conf"
    policy = tmp_path / "sbc-policy"
    policy.mkdir()
    zone = tmp_path / "localtime"
    prog = tmp_path / "kamailio"
    mods = tmp_path / "modules"
    mods.mkdir()
    cfg.write_text("route {}\n")
    conf.write_text('SBC_ENABLED="1"\n')
    (policy / "plan").write_text("1\n")
    (policy / "trunks").write_text("2\n")
    zone.write_bytes(b"TZif-utc")
    prog.write_bytes(b"\x7fELF")
    (mods / "tm.so").write_bytes(b"tm")

    def fp():
        return restart.fingerprint((str(cfg), str(conf)), str(policy), str(zone),
                                   (str(prog),), str(mods / "*.so"))

    return {"cfg": cfg, "conf": conf, "policy": policy, "zone": zone, "prog": prog,
            "mods": mods, "fp": fp}


def test_fingerprint_is_stable(files):
    assert files["fp"]() == files["fp"]()
    assert len(files["fp"]()) == 64


@pytest.mark.parametrize("change", [
    lambda f: f["cfg"].write_text("route { exit; }\n"),
    lambda f: f["conf"].write_text('SBC_ENABLED="0"\n'),
    lambda f: (f["policy"] / "plan").write_text("2\n"),
    lambda f: (f["policy"] / "version").write_text("3\n"),
    lambda f: (f["policy"] / "trunks").unlink(),
    lambda f: f["zone"].write_bytes(b"TZif-new-york"),
    lambda f: f["prog"].write_bytes(b"\x7fELF-upgraded"),
    lambda f: (f["mods"] / "tmrec.so").write_bytes(b"tmrec"),
    lambda f: f["cfg"].unlink(),
])
def test_any_change_changes_the_fingerprint(files, change):
    before = files["fp"]()
    change(files)
    assert files["fp"]() != before


def test_content_moved_between_files_still_differs(files):
    before = files["fp"]()
    files["cfg"].write_text("")
    files["conf"].write_text('route {}\nSBC_ENABLED="1"\n')
    assert files["fp"]() != before


def test_record_and_read_back(tmp_path):
    path = tmp_path / "run" / "running.sha256"
    restart.record(str(path), "ab" * 32)
    assert restart.recorded(str(path)) == "ab" * 32
    assert oct(path.stat().st_mode & 0o777) == "0o644"
    assert restart.recorded(str(tmp_path / "missing")) is None


@pytest.mark.parametrize("running, current, last, stale", [
    (True, "a", "a", False),
    (True, "b", "a", True),
    (True, "a", None, True),      # first upgrade: the old setup.sh wrote nothing
    (False, "b", "a", False),     # stopped: the next start reads the new files
    (False, "a", None, False),
])
def test_stale(running, current, last, stale):
    assert restart.is_stale(running, current, last) is stale


@pytest.mark.parametrize("text, on", [
    ('SBC_ENABLED="1"\nSBC_EXT_IF="em0"\n', True),
    ("SBC_ENABLED='1'\n", True),
    ('SBC_ENABLED="0"\n', False),
    ('# SBC_ENABLED="1"\n', False),
    ("", False),
])
def test_enabled_reads_the_rendered_setting(tmp_path, text, on):
    conf = tmp_path / "sbc.conf"
    conf.write_text(text)
    assert restart.enabled(str(conf)) is on
    assert restart.enabled(str(tmp_path / "missing")) is False


# --- Busy or idle ----------------------------------------------------------


def stats(active=0, early=0):
    return [f"dialog:active_dialogs = {active}", f"dialog:early_dialogs = {early}",
            "dialog:processed_dialogs = 9"]


def rpc_returning(result):
    def rpc(method, params=(), timeout=None, allowed=live.ALLOWED):
        assert (method, tuple(params)) in allowed
        if isinstance(result, Exception):
            raise result
        return result
    return rpc


def relay_returning(reply):
    def relay(command):
        assert command == "I"
        if isinstance(reply, Exception):
            raise reply
        return reply
    return relay


@pytest.mark.parametrize("result, reply, expected", [
    (stats(), IDLE_RELAY, 0),
    (stats(active=1), IDLE_RELAY, 1),
    (stats(early=2), IDLE_RELAY, 2),
    (stats(), IDLE_RELAY.replace("active sessions: 0", "active sessions: 1"), 1),
    # One call is a dialog and a relay session: counted once (#119).
    (stats(active=1), IDLE_RELAY.replace("active sessions: 0", "active sessions: 1"), 1),
    (stats(active=2, early=1), IDLE_RELAY.replace("active sessions: 0", "active sessions: 2"), 3),
    (stats(active=1), IDLE_RELAY.replace("active sessions: 0", "active sessions: 3"), 3),
    (stats(), IDLE_RELAY.replace("active sessions: 0", "active sessions: -1"), 0),
    (stats(), live.Unavailable("no reply"), None),           # rtpproxy silent: busy
    (stats(), "garbage", None),                              # unreadable: busy
    (["dialog:active_dialogs = 0"], IDLE_RELAY, None),       # a value missing: busy
    ("not a list", IDLE_RELAY, None),
])
def test_calls_up(tmp_path, result, reply, expected):
    fifo = tmp_path / "kamailio_rpc.fifo"
    fifo.write_text("")
    assert restart.calls_up(rpc_returning(result), relay_returning(reply), str(fifo)) == expected


def test_kamailio_silent_with_a_fifo_is_busy(tmp_path):
    fifo = tmp_path / "kamailio_rpc.fifo"
    fifo.write_text("")
    assert restart.calls_up(rpc_returning(live.Unavailable("no reply")),
                            relay_returning(IDLE_RELAY), str(fifo)) is None


def test_kamailio_without_json_rpc_leaves_it_to_rtpproxy(tmp_path):
    fifo = str(tmp_path / "no-fifo")
    nope = rpc_returning(live.Unavailable("ENOENT"))
    assert restart.calls_up(nope, relay_returning(IDLE_RELAY), fifo) == 0
    busy = IDLE_RELAY.replace("active sessions: 0", "active sessions: 3")
    assert restart.calls_up(nope, relay_returning(busy), fifo) == 3


def test_only_the_dialog_statistics_are_asked_for():
    assert restart.ALLOWED == {("stats.get_statistics", ("dialog:",))}
    with pytest.raises(ValueError):
        live.rpc("dlg.list", allowed=restart.ALLOWED)
    with pytest.raises(ValueError):
        live.rpc("htable.seti", ("sbcctl", "outbound_block", 1), allowed=restart.ALLOWED)


# --- The waiting loop ------------------------------------------------------


class Fake:
    """Drives a Waiter: a clock that moves only when it sleeps."""

    def __init__(self, calls, stale=True, running=True, is_enabled=True, check=(True, ""),
                 restart_code=0, max_steps=10000):
        self.now = 0.0
        self.calls_seq = list(calls)
        self.last_calls = self.calls_seq[-1] if self.calls_seq else 0
        self.stale_value = stale
        self.running_value = running
        self.enabled_value = is_enabled
        self.logged: list[tuple[int, str]] = []
        self.restarts = 0
        self.sleeps: list[float] = []
        self.steps = 0
        self.max_steps = max_steps
        w = restart.Waiter()
        w.sleep = self.sleep
        w.clock = lambda: self.now
        w.log = lambda line, priority: self.logged.append((priority, line))
        w.enabled = lambda: self.enabled_value
        w.running = lambda: self.running_value
        w.stale = lambda: self.stale_value() if callable(self.stale_value) else self.stale_value
        w.calls = self.calls
        w.config_ok = lambda: check
        w.restart = self.restart
        self.restart_code = restart_code
        self.waiter = w

    def sleep(self, seconds):
        self.steps += 1
        if self.steps > self.max_steps:
            raise RuntimeError("the loop did not end")
        self.sleeps.append(seconds)
        self.now += seconds

    def calls(self):
        if self.calls_seq:
            self.last_calls = self.calls_seq.pop(0)
        return self.last_calls

    def restart(self):
        self.restarts += 1
        return self.restart_code


def test_idle_twice_restarts():
    fake = Fake(calls=[0, 0])
    assert fake.waiter.run() == "restarted"
    assert fake.restarts == 1
    assert fake.sleeps == [restart.INTERVAL, restart.SETTLE]
    assert fake.logged == [(restart.syslog.LOG_NOTICE,
                            "os-sbc: restarting the SBC to load the upgraded configuration")]


def test_a_call_in_the_second_read_waits_for_the_next_minute():
    fake = Fake(calls=[0, 1, 0, 0])
    assert fake.waiter.run() == "restarted"
    assert fake.sleeps == [restart.INTERVAL, restart.SETTLE, restart.INTERVAL, restart.SETTLE]


@pytest.mark.parametrize("busy", [1, 5, None])
def test_never_restarts_while_busy(busy):
    fake = Fake(calls=[busy], max_steps=200)
    with pytest.raises(RuntimeError):
        fake.waiter.run()
    assert fake.restarts == 0


def test_calls_end_after_a_while():
    fake = Fake(calls=[2, 2, 1, None, 0, 0])
    assert fake.waiter.run() == "restarted"
    assert fake.restarts == 1
    assert fake.now == 5 * restart.INTERVAL + restart.SETTLE


@pytest.mark.parametrize("kwargs, why", [
    ({"stale": False}, "up to date"),
    ({"running": False}, "not running"),
    ({"is_enabled": False}, "not running"),
])
def test_exits_without_restarting(kwargs, why):
    fake = Fake(calls=[0, 0], **kwargs)
    assert fake.waiter.run() == why
    assert fake.restarts == 0 and fake.logged == []


def test_applied_meanwhile_is_not_restarted_again():
    answers = [True, False]
    fake = Fake(calls=[0, 0], stale=lambda: answers.pop(0) if answers else False)
    assert fake.waiter.run() == "up to date"
    assert fake.restarts == 0


def test_a_configuration_kamailio_refuses_keeps_the_old_one_running():
    fake = Fake(calls=[0, 0], check=(False, "ERROR: bad config file (3 errors)"))
    assert fake.waiter.run() == "check failed"
    assert fake.restarts == 0
    ((priority, line),) = fake.logged
    assert priority == restart.syslog.LOG_ALERT
    assert line.startswith("os-sbc ALERT restart-pending: the upgraded configuration fails")
    assert line.endswith("ERROR: bad config file (3 errors)")


def test_a_failed_restart_is_an_alert():
    fake = Fake(calls=[0, 0], restart_code=1)
    assert fake.waiter.run() == "restart failed"
    assert fake.logged[-1] == (restart.syslog.LOG_ALERT,
                               "os-sbc ALERT restart-pending: configctl sbc restart failed (1)")


def test_alert_after_24_hours_and_every_24_hours():
    minutes = 24 * 60 * 3 + 30  # busy for a little over three days
    fake = Fake(calls=[1] * minutes + [0, 0])
    assert fake.waiter.run() == "restarted"
    alerts = [line for priority, line in fake.logged if priority == restart.syslog.LOG_ALERT]
    assert alerts == ["os-sbc ALERT restart-pending: 24 h", "os-sbc ALERT restart-pending: 48 h",
                      "os-sbc ALERT restart-pending: 72 h"]


def test_no_alert_before_24_hours():
    fake = Fake(calls=[1] * (24 * 60 - 1) + [0, 0])
    assert fake.waiter.run() == "restarted"
    assert all(p != restart.syslog.LOG_ALERT for p, _ in fake.logged)


# --- Status ----------------------------------------------------------------


def test_helper_waiting_follows_the_pid_file_lock(tmp_path):
    pid = tmp_path / "restart-wait.pid"
    assert restart.helper_waiting(str(pid)) == (False, 0)
    pid.write_text("123\n")
    assert restart.helper_waiting(str(pid)) == (False, 0)   # left behind, not locked
    holder = os.open(pid, os.O_RDWR)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        waiting, since = restart.helper_waiting(str(pid))
        assert waiting and since == int(pid.stat().st_mtime)
    finally:
        os.close(holder)
    assert restart.helper_waiting(str(pid)) == (False, 0)


@pytest.fixture
def status_env(monkeypatch):
    env = {"running": True, "fp": "new", "last": "old", "waiting": (True, 1766500000), "calls": 2}
    monkeypatch.setattr(restart, "kamailio_running", lambda: env["running"])
    monkeypatch.setattr(restart, "fingerprint", lambda: env["fp"])
    monkeypatch.setattr(restart, "recorded", lambda: env["last"])
    monkeypatch.setattr(restart, "helper_waiting", lambda: env["waiting"])
    monkeypatch.setattr(restart, "calls_up", lambda: env["calls"])
    return env


def test_status_pending_after_an_upgrade(status_env, capsys):
    assert restart.main(["status"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok", "running": True, "stale": True, "pending": True, "since": 1766500000, "calls": 2}


def test_status_stale_without_a_helper(status_env):
    status_env["waiting"] = (False, 0)
    assert restart.status() == {"status": "ok", "running": True, "stale": True, "pending": False,
                                "since": 0, "calls": 2}


def test_status_up_to_date_is_never_pending(status_env):
    status_env["last"] = "new"
    out = restart.status()
    assert out["stale"] is False and out["pending"] is False and out["since"] == 0


def test_status_stopped(status_env):
    status_env["running"] = False
    status_env["calls"] = None
    assert restart.status() == {"status": "ok", "running": False, "stale": False, "pending": False,
                                "since": 0, "calls": 0}


# --- Packaging, configd, API, ACL -------------------------------------------


def test_configd_action_takes_no_parameters_and_logs_nothing():
    conf = configparser.ConfigParser(delimiters=(":",), interpolation=None)
    conf.read(SRC / "service/conf/actions.d/actions_sbc.conf")
    action = conf["restart_status"]
    assert action["command"].endswith("/SBC/restart.py status")
    assert action["parameters"] == "" and action["type"] == "script_output"
    assert "message" not in action
    # configd keeps actions in a tree split at dots: "restart.<x>" would
    # collide with the restart action itself.
    assert not [name for name in conf.sections() if name.startswith("restart.")]


def test_status_endpoint_is_read_only_and_restart_is_not():
    root = ET.parse(SRC / "mvc/app/models/OPNsense/SBC/ACL/ACL.xml").getroot()
    readonly = [p.text for p in root.find("page-services-sbc-live").findall("patterns/pattern")]
    admin = [p.text for p in root.find("page-services-sbc").findall("patterns/pattern")]

    def ok(patterns, url):
        return any(fnmatch.fnmatchcase(url, p) for p in patterns)

    assert ok(readonly, "api/sbc/live/restart_status")
    assert not ok(readonly, "api/sbc/service/restart")
    assert ok(admin, "api/sbc/live/restart_status") and ok(admin, "api/sbc/service/restart")
    php = (SRC / "mvc/app/controllers/OPNsense/SBC/Api/LiveController.php").read_text()
    assert "public function restartStatusAction()" in php
    assert "'sbc restart_status'" in php


def test_pages_include_the_notice_and_gate_the_button():
    views = SRC / "mvc/app/views/OPNsense/SBC"
    for page in ("index.volt", "live.volt"):
        assert "{{ partial('OPNsense/SBC/restart') }}" in (views / page).read_text(), page
    notice = (views / "restart.volt").read_text()
    assert "canRestart" in notice and "/api/sbc/live/restart_status" in notice
    assert "/api/sbc/service/restart" in notice
    live_page = (SRC / "mvc/app/controllers/OPNsense/SBC/LiveController.php").read_text()
    assert "'/api/sbc/service/restart'" in live_page and "canRestart" in live_page
    assert "canRestart = true" in (SRC / "mvc/app/controllers/OPNsense/SBC/IndexController.php").read_text()


def test_install_script_starts_one_helper_with_daemon():
    text = (ROOT / "+POST_INSTALL.post").read_text()
    assert "/usr/sbin/daemon -f -p /var/run/sbc/restart-wait.pid" in text
    assert "SBC/restart.py wait" in text
    assert "configctl sbc restart" not in text  # never restarts at install time


def test_setup_records_and_stop_forgets():
    setup = (SCRIPTS / "setup.sh").read_text()
    assert '/restart.py" record' in setup
    # Recorded after the policy files' owner is fixed and the config is written.
    assert setup.index("restart.py") > setup.index('chown -R root:kamailio "${POLICY}"')
    assert "rm -f /var/run/sbc/running.sha256" in (SCRIPTS / "sbc.sh").read_text()


def test_helper_sends_only_read_only_commands_and_one_action():
    text = (SCRIPTS / "restart.py").read_text()
    assert restart.RESTART == ("/usr/local/sbin/configctl", "sbc", "restart")
    assert "shell=True" not in text
    assert text.count("subprocess.run(") == 3  # rc status, kamailio -c, configctl
