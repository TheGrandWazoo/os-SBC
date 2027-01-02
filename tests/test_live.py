"""The live view (DES-SBC-0003, #90).

T-MON-1: the helper parses Kamailio and rtpproxy replies recorded in the lab
(tests/fixtures/live, RES-SBC-0006). T-MON-2: hostile SIP values come out
trimmed and printable, the call list is capped, and only allow-listed
commands can be sent. T-MON-3: the read-only ACL reaches the live page and
its API, nothing else. Plus the packaging around it: configd actions, the
widget, the menu and the syslog filter.
"""

from __future__ import annotations

import configparser
import fnmatch
import getpass
import importlib.util
import json
import os
import re
import socket
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src/opnsense"
FIXTURES = ROOT / "tests/fixtures/live"
CONFIGS = ROOT / "tests/fixtures/config"
LAB_TRUNK = "e468a94a-b9b3-4049-adbf-85f00b6927ac"

spec = importlib.util.spec_from_file_location("live", SRC / "scripts/OPNsense/SBC/live.py")
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


def fixture(name: str):
    path = FIXTURES / name
    if path.suffix == ".json":
        return json.loads(path.read_text())["result"]
    return path.read_text()


# --- T-MON-1: recorded replies ---------------------------------------------


def test_two_calls_answered():
    out = live.parse_calls(fixture("dlg-list-two.json"), {LAB_TRUNK: "Lab carrier"}, now=1797958899)
    assert out["status"] == "ok" and out["total"] == 2
    by_dir = {c["direction"]: c for c in out["calls"]}
    assert set(by_dir) == {"trunk-in", "trunk-out"}
    inbound, outbound = by_dir["trunk-in"], by_dir["trunk-out"]
    assert inbound == {"direction": "trunk-in", "trunk": "Lab carrier", "phone": "",
                       "caller": "carrier", "callee": "7000", "state": "answered",
                       "duration": 2, "ringing_for": 0}
    assert outbound["caller"] == "pbx" and outbound["callee"] == "15550100"
    assert outbound["state"] == "answered" and outbound["duration"] == 6
    # Oldest call first.
    assert [c["direction"] for c in out["calls"]] == ["trunk-out", "trunk-in"]


def test_ringing_call_counts_ring_time():
    entries = fixture("dlg-list-early.json")
    init = entries[0]["init_ts"]
    out = live.parse_calls(entries, {}, now=init + 4)
    (call,) = out["calls"]
    assert call["state"] == "ringing" and call["duration"] == 0 and call["ringing_for"] == 4
    assert call["trunk"] == ""  # no name known for the lab trunk here


def test_ending_call_and_empty_list():
    states = sorted(c["state"] for c in live.parse_calls(fixture("dlg-list-ending.json"), {}, 0)["calls"])
    assert states == ["answered", "ending"]
    assert live.parse_calls(fixture("dlg-list-empty.json"), {}, 0) == {"status": "ok", "total": 0, "calls": []}


def test_phone_call_from_recording():
    # The recording also holds the INVITE the PBX challenged: ended, never
    # answered, no labels. It is not a call and is left out.
    entries = fixture("dlg-list-phone-in.json")
    assert (entries[0]["state"], entries[0]["start_ts"]) == (5, 0)
    out = live.parse_calls(entries, {}, 0)
    assert out["total"] == 1
    (call,) = out["calls"]
    assert call["direction"] == "phone-in" and call["callee"] == "*43" and call["caller"] == "1001"
    assert call["trunk"] == ""


def test_stats_from_recording():
    statistics = fixture("stats.json")
    values = live.parse_statistics(statistics)
    out = live.build_stats(statistics, fixture("htable-stats.json"), fixture("rtpproxy-I-2.txt").split(" ", 1)[1])
    assert out["kamailio"] == "running" and out["rtpproxy"] == "running"
    s = out["stats"]
    assert s["relay_sessions"] == 2 and s["relay_streams"] == 4
    assert s["failed_calls"] == max(0, values["dialog:failed_dialogs"] - values["script:sbc:challenged_invites"])
    assert s["shm_total"] == 67108864 and 0 < s["shm_used"] < s["shm_total"]
    assert s["banned_sources"] == 1
    assert set(s) >= set(live.STATS) | {"failed_calls", "banned_sources"}


def test_rtpproxy_idle_reply():
    reply = fixture("rtpproxy-I-0.txt").split(" ", 1)[1]
    assert live.parse_rtpproxy(reply) == {"relay_sessions": 0, "relay_streams": 0}


def test_daemons_not_responding():
    out = live.build_stats(None, None, None)
    assert out == {"status": "ok", "kamailio": "not responding", "rtpproxy": "not responding", "stats": {}}


def test_bans_from_recording():
    out = live.parse_bans(fixture("htable-dump-ipban.json"), 30)
    assert out["total"] == 1 and out["ban_minutes"] == 30
    assert out["bans"] == [{"address": "198.51.100.13", "since": 1797959319, "until": 1797959319 + 1800}]


def test_old_ban_value_has_no_time():
    dump = [{"entry": 1, "size": 1, "slot": [{"name": "198.51.100.9", "value": 1, "type": "int"}]}]
    assert live.parse_bans(dump, 60)["bans"] == [{"address": "198.51.100.9", "since": 0, "until": 0}]


def test_settings_from_config():
    names, minutes = live.settings(str(CONFIGS / "enabled.xml"))
    assert names == {"11111111-2222-3333-4444-555555555555": "Carrier A",
                     "66666666-7777-8888-9999-000000000000": "Carrier B"}
    assert minutes == 30
    assert live.settings(str(CONFIGS / "missing.xml")) == ({}, 60)


# --- T-MON-2: hostile input, limits, allow-list ----------------------------


def hostile_entry(**overrides):
    entry = {
        "from_uri": "sip:<script>alert(1)</script>\r\nX-Evil: 1@198.51.100.66",
        "to_uri": "sip:" + "9" * 300 + "@198.51.100.1",
        "state": 4, "start_ts": 100, "init_ts": 90, "duration": 10,
        "call-id": "secret-call-id", "caller": {"contact": "sip:x@10.0.0.5"},
        "variables": [{"sbc_dir": "<b>trunk-in</b>"}, {"sbc_trunk": "../../etc"},
                      {"sbc_peer": "not-an-address"}],
    }
    entry.update(overrides)
    return entry


def test_hostile_values_are_trimmed_and_printable():
    (call,) = live.parse_calls([hostile_entry()], {"x": "y"}, now=200)["calls"]
    assert "\r" not in call["caller"] and "\n" not in call["caller"]
    assert all(" " <= c <= "~" for value in call.values() if isinstance(value, str) for c in value)
    assert len(call["callee"]) == live.FIELD_MAX
    assert call["direction"] == "" and call["trunk"] == "" and call["phone"] == ""
    # Only the fields the page shows: no Call-ID, Contacts or tags.
    assert set(call) == {"direction", "trunk", "phone", "caller", "callee", "state", "duration", "ringing_for"}
    assert "secret-call-id" not in json.dumps(call)


def test_unicode_and_control_characters():
    entry = hostile_entry(from_uri="sip:\u202e\u0000caf\u00e9\x07@h", variables=[{"sbc_peer": "198.51.100.11"}])
    (call,) = live.parse_calls([entry], {}, 0)["calls"]
    assert call["caller"] == "??caf??"
    assert call["phone"] == "198.51.100.11"


def test_odd_types_do_not_break_parsing():
    junk = ["text", 5, None, {"state": "4", "duration": "12", "start_ts": "1", "init_ts": None,
                               "from_uri": 7, "to_uri": None, "variables": ["x", {"sbc_dir": "trunk-out"}]}]
    out = live.parse_calls(junk, {}, 0)
    assert out["total"] == 1
    (call,) = out["calls"]
    assert call["state"] == "answered" and call["duration"] == 12 and call["direction"] == "trunk-out"
    assert call["caller"] == "" and call["callee"] == ""
    for bad in (None, {}, "x", 3):
        assert live.parse_calls(bad, {}, 0)["calls"] == []
        assert live.parse_bans(bad, 60)["bans"] == []
        assert live.parse_statistics(bad) == {}


def test_call_list_is_capped():
    entries = [hostile_entry(init_ts=i) for i in range(live.MAX_CALLS + 100)]
    out = live.parse_calls(entries, {}, 0)
    assert out["total"] == live.MAX_CALLS + 100 and len(out["calls"]) == live.MAX_CALLS


def test_hostile_ban_names_are_dropped():
    dump = [{"slot": [{"name": "<img src=x>", "value": 1797959319}, {"name": "198.51.100.66", "value": "x"},
                      {"name": "2001:db8::1", "value": 1797959319}]}]
    out = live.parse_bans(dump, 60)
    assert [b["address"] for b in out["bans"]] == ["2001:db8::1", "198.51.100.66"]


def test_hostile_trunk_names_from_config():
    names, _ = live.settings(str(CONFIGS / "hostile-trunks.xml"))
    for name in names.values():
        assert "\n" not in name and len(name) <= live.FIELD_MAX


@pytest.mark.parametrize("method,params", [
    ("core.kill", ()), ("htable.delete", ("ipban", "198.51.100.66")), ("htable.dump", ("authfail",)),
    ("cfg.set", ()), ("dlg.terminate_dlg", ()), ("dlg.list", ("x",)),
])
def test_only_allow_listed_rpc(method, params):
    with pytest.raises(ValueError):
        live.rpc(method, params)


def test_only_allow_listed_rtpproxy_commands():
    for command in ("X", "D 1 2", "I\nX", "Ib"):
        with pytest.raises(ValueError):
            live.rtpproxy(command)


def test_allow_list_is_read_only():
    assert {m for m, _ in live.ALLOWED} == {"dlg.list", "stats.get_statistics", "htable.stats", "htable.dump",
                                            "htable.get", "dispatcher.list"}
    # Trunk health is read with no parameters; dispatcher.set_state and
    # dispatcher.reload are never sent (#188).
    assert {p for m, p in live.ALLOWED if m == "dispatcher.list"} == {()}
    assert {p for m, p in live.ALLOWED if m == "htable.dump"} == {("ipban",), ("fraud",)}
    # The kill switch is read here, never set (outbound.py sets it, #102).
    assert {p for m, p in live.ALLOWED if m == "htable.get"} == {("sbcctl", "outbound_block")}


# --- Trunks table (DES-SBC-0004 section 8), from replies recorded on a running Kamailio

CI_TRUNK = "11111111-2222-3333-4444-555555555555"
RECORDED_AT = 5993261 * 300 + 10  # in the bucket the recording used


def test_trunks_from_recording():
    trunks = live.trunk_settings(str(CONFIGS / "enabled.xml"))
    assert trunks == [{"uuid": CI_TRUNK, "name": "Carrier A", "concurrent_limit": 2, "hourly_limit": 8}]
    out = live.build_trunks(trunks, fixture("dlg-list-trunk-out.json"), fixture("htable-dump-fraud.json"), RECORDED_AT)
    # One call ringing; two ended calls are listed as ending (state 5) and not counted.
    assert out == {"status": "ok", "outbound_block": None, "trunks": [{
        "name": "Carrier A", "outbound_now": 1, "concurrent_limit": 2,
        "last_hour": 3, "hourly_limit": 8, "refused_last_hour": 1, "health": "not probed"}]}


# --- Trunk health (#188, ADR-SBC-0024 point 10): dispatcher.list as Kamailio 6.0
# sends it, with the health fixture's two trunks, one down.

HEALTH_B = "22222222-3333-4444-5555-666666666666"


def test_health_from_recording():
    assert live.parse_health(fixture("dispatcher-list.json")) == {CI_TRUNK: "up", HEALTH_B: "down"}


def test_health_in_the_trunks_table():
    trunks = live.trunk_settings(str(CONFIGS / "health.xml"))
    health = live.parse_health(fixture("dispatcher-list.json"))
    out = live.build_trunks(trunks, [], [], RECORDED_AT, None, health)
    assert [(t["name"], t["health"]) for t in out["trunks"]] == [("Carrier A", "up"), ("Carrier B", "down")]
    # Without dispatcher (no trunk probed), every trunk is "not probed".
    out = live.build_trunks(trunks, [], [], RECORDED_AT)
    assert {t["health"] for t in out["trunks"]} == {"not probed"}


@pytest.mark.parametrize("flags,state", [("AP", "up"), ("TP", "up"), ("IP", "down"), ("DX", "down"), ("A", "up")])
def test_health_states(flags, state):
    reply = {"RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": flags, "ATTRS": {"DUID": CI_TRUNK}}}]}}]}
    assert live.parse_health(reply) == {CI_TRUNK: state}


@pytest.mark.parametrize("reply", [
    None, [], {}, "AP", 7, {"RECORDS": "x"},
    {"RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": "ZZ", "ATTRS": {"DUID": CI_TRUNK}}}]}}]},
    {"RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": 1, "ATTRS": {"DUID": CI_TRUNK}}}]}}]},
    {"RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": "AP", "ATTRS": {"DUID": ""}}}]}}]},
    {"RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": "AP", "ATTRS": "duid=x"}}]}}]},
])
def test_health_ignores_odd_replies(reply):
    assert live.parse_health(reply) == {}


def test_health_duid_is_trimmed():
    reply = {"RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": "AP", "ATTRS": {"DUID": "x\n<b>" * 40}}}]}}]}
    (uuid,) = live.parse_health(reply)
    assert "\n" not in uuid and len(uuid) <= live.FIELD_MAX


# Replies of htable.get sbcctl outbound_block, as Kamailio 6.0 sends them (#102).
BLOCK_ON = {"item": {"name": "outbound_block", "value": 1, "flags": 0, "expire": "NEVER"}}
BLOCK_OFF = {"item": {"name": "outbound_block", "value": 0, "flags": 0, "expire": "NEVER"}}


def test_kill_switch_state_for_the_banner():
    trunks = live.trunk_settings(str(CONFIGS / "enabled.xml"))
    assert live.build_trunks(trunks, [], [], RECORDED_AT, BLOCK_ON)["outbound_block"] is True
    assert live.build_trunks(trunks, [], [], RECORDED_AT, BLOCK_OFF)["outbound_block"] is False


@pytest.mark.parametrize("reply", [
    None, [], "1", {"item": None}, {"item": {"value": 2}}, {"item": {"value": True}},
    {"item": {"value": "on"}}, {"item": {"value": -1}}, {"item": {"value": [1]}},
])
def test_kill_switch_state_unknown_for_anything_else(reply):
    assert live.parse_block(reply) is None


def test_trunks_count_only_the_last_twelve_buckets():
    now = RECORDED_AT + 12 * live.BUCKET  # the recorded bucket is now 12 buckets old
    out = live.build_trunks(live.trunk_settings(str(CONFIGS / "enabled.xml")), [], fixture("htable-dump-fraud.json"), now)
    assert out["trunks"][0]["last_hour"] == 0 and out["trunks"][0]["refused_last_hour"] == 0
    now = RECORDED_AT + 11 * live.BUCKET
    out = live.build_trunks(live.trunk_settings(str(CONFIGS / "enabled.xml")), [], fixture("htable-dump-fraud.json"), now)
    assert out["trunks"][0]["last_hour"] == 3


def test_trunks_ignore_hostile_keys_and_values():
    fraud = [{"slot": [
        {"name": "out:x:notanumber", "value": 5}, {"name": "zzz:x:1", "value": 5},
        {"name": "out:a:b:c", "value": 5}, {"name": 7, "value": 5}, {"name": f"out:{CI_TRUNK}:99999999", "value": -4},
        {"name": f"ref:{CI_TRUNK}:99999999", "value": "2"}, "junk"]}, "junk"]
    out = live.last_hour(fraud, 99999999 * live.BUCKET)
    assert out == {("out", CI_TRUNK): 0, ("ref", CI_TRUNK): 2}


def test_trunk_limits_from_hostile_config():
    trunks = live.trunk_settings(str(CONFIGS / "hostile-trunks.xml"))
    assert len(trunks) == 3
    for trunk in trunks:
        assert trunk["concurrent_limit"] == 10 and trunk["hourly_limit"] == 60
        assert "\n" not in trunk["name"] and len(trunk["name"]) <= live.FIELD_MAX
    assert live.trunk_settings("/nonexistent") == []


# --- Per-source call limit (#106, DES-SBC-0004 section 11) ------------------


def phone_dialog(peer: object, state: int = 3, direction: str = "phone-in") -> dict:
    """A dlg.list entry as route[DLG_START] labels a call from a remote phone."""
    return {"state": state, "init_ts": 1, "start_ts": 1 if state in (3, 4) else 0,
            "profiles": [{"phone_src": peer}],
            "variables": [{"sbc_dir": direction}, {"sbc_peer": peer}]}


def test_sources_count_live_phone_calls_by_address():
    dialogs = [
        phone_dialog("198.51.100.82"), phone_dialog("198.51.100.82", state=1),
        phone_dialog("198.51.100.83", state=2),
        phone_dialog("198.51.100.84", state=5),  # ending: not counted
        phone_dialog("198.51.100.85", direction="phone-out"),  # the PBX calling a phone
        phone_dialog("198.51.100.86", direction="trunk-in"),
    ]
    fraud = [{"slot": [{"name": "ref:sources:100", "value": 3}, {"name": "ref:sources:88", "value": 9},
                       {"name": f"ref:{CI_TRUNK}:100", "value": 4}]}]
    out = live.build_sources(2, dialogs, fraud, 100 * live.BUCKET)
    # Bucket 88 is more than an hour old; a trunk's refusals are its own.
    assert out == {"status": "ok", "limit": 2, "refused_last_hour": 3, "total": 2,
                   "sources": [{"address": "198.51.100.82", "calls": 2}, {"address": "198.51.100.83", "calls": 1}]}


def test_sources_are_capped_and_sorted_by_calls_then_address():
    dialogs = [phone_dialog(f"203.0.113.{n}") for n in range(30, 0, -1)]
    dialogs += [phone_dialog("203.0.113.200")] * 3 + [phone_dialog("2001:db8::1")] * 3
    out = live.build_sources(10, dialogs, [], 0)
    assert out["total"] == 32 and len(out["sources"]) == live.MAX_SOURCES
    assert [s["address"] for s in out["sources"][:3]] == ["203.0.113.200", "2001:db8::1", "203.0.113.1"]
    assert out["sources"][3] == {"address": "203.0.113.2", "calls": 1}


@pytest.mark.parametrize("peer", ["", "x", "198.51.100.300", "198.51.100.82\nos-sbc", 7, None, ["198.51.100.82"]])
def test_sources_drop_hostile_addresses(peer):
    out = live.build_sources(10, [phone_dialog(peer), "junk", {"state": "3"}], "junk", 0)
    assert out["sources"] == [] and out["total"] == 0 and out["refused_last_hour"] == 0


def test_source_limit_from_config():
    assert live.source_limit(str(CONFIGS / "enabled.xml")) == 2
    # Hostile, missing or out of range: the default.
    assert live.source_limit(str(CONFIGS / "hostile-general.xml")) == 10
    assert live.source_limit(str(CONFIGS / "disabled.xml")) == 10
    assert live.source_limit("/nonexistent") == 10


def test_sources_command_reports_kamailio_down(monkeypatch):
    def down(*_args, **_kwargs):
        raise live.Unavailable("no reply")
    monkeypatch.setattr(live, "rpc", down)
    assert live.sources(str(CONFIGS / "enabled.xml")) == {
        "status": "kamailio not responding", "limit": 2, "refused_last_hour": 0, "total": 0, "sources": []}


# --- The transports, with stand-in daemons ----------------------------------


@pytest.fixture
def fake_kamailio(tmp_path, monkeypatch):
    """A stand-in for jsonrpcs on a FIFO, answering every request with `reply`."""
    fifo = tmp_path / "kamailio_rpc.fifo"
    os.mkfifo(fifo, 0o600)
    monkeypatch.setattr(live, "RPC_FIFO", str(fifo))
    monkeypatch.setattr(live, "RPC_REPLY_DIR", str(tmp_path))
    monkeypatch.setattr(live, "RPC_USER", getpass.getuser())
    state = {"reply": {"jsonrpc": "2.0", "result": [], "id": 1}, "requests": []}

    def serve():
        while True:
            with open(fifo) as requests:
                for line in requests:
                    request = json.loads(line)
                    if request.get("method") == "stop":
                        return
                    state["requests"].append(request)
                    with open(tmp_path / request["reply_name"], "w") as out:
                        out.write(json.dumps(state["reply"]))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield state, tmp_path
    with open(fifo, "w") as stop:
        stop.write(json.dumps({"method": "stop"}) + "\n")
    thread.join(timeout=2)


def test_rpc_over_fifo_with_a_large_reply(fake_kamailio):
    state, directory = fake_kamailio
    calls = [hostile_entry(init_ts=i) for i in range(200)]
    state["reply"] = {"jsonrpc": "2.0", "result": calls, "id": 1}
    result = live.rpc("dlg.list")
    assert len(json.dumps(result)) > 100_000 and len(result) == 200
    (request,) = state["requests"]
    assert request["method"] == "dlg.list" and "params" not in request
    assert request["reply_name"].replace("_", "").isalnum()
    assert sorted(p.name for p in directory.iterdir()) == ["kamailio_rpc.fifo"]  # reply FIFO removed


def test_rpc_sends_fixed_params(fake_kamailio):
    state, _ = fake_kamailio
    live.rpc("htable.dump", ("ipban",))
    assert state["requests"][0]["params"] == ["ipban"]


def test_rpc_error_reply_is_unavailable(fake_kamailio):
    state, _ = fake_kamailio
    state["reply"] = {"jsonrpc": "2.0", "error": {"code": 500}, "id": 1}
    with pytest.raises(live.Unavailable):
        live.rpc("dlg.list")


def test_rpc_without_kamailio(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "RPC_FIFO", str(tmp_path / "absent.fifo"))
    monkeypatch.setattr(live, "RPC_REPLY_DIR", str(tmp_path))
    monkeypatch.setattr(live, "RPC_USER", getpass.getuser())
    with pytest.raises(live.Unavailable):
        live.rpc("dlg.list", timeout=0.5)
    assert list(tmp_path.iterdir()) == []
    # No reader on the FIFO: Kamailio is not running.
    os.mkfifo(tmp_path / "idle.fifo")
    monkeypatch.setattr(live, "RPC_FIFO", str(tmp_path / "idle.fifo"))
    with pytest.raises(live.Unavailable):
        live.rpc("dlg.list", timeout=0.5)
    assert [p.name for p in tmp_path.iterdir()] == ["idle.fifo"]
    monkeypatch.setattr(live, "RPC_REPLY_DIR", str(tmp_path / "missing"))
    with pytest.raises(live.Unavailable):
        live.rpc("dlg.list", timeout=0.5)


def test_calls_command_reports_kamailio_down(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(live, "RPC_FIFO", str(tmp_path / "absent.fifo"))
    monkeypatch.setattr(live, "RPC_REPLY_DIR", str(tmp_path))
    assert live.main(["calls", "--config", str(CONFIGS / "enabled.xml")]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "kamailio not responding", "total": 0, "calls": []}
    with pytest.raises(SystemExit):
        live.main(["delete"])


@pytest.fixture
def fake_rtpproxy(monkeypatch):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    monkeypatch.setattr(live, "RTPPROXY", sock.getsockname())
    behaviour = {"cookie": True}

    def serve():
        data, peer = sock.recvfrom(1024)
        cookie = data.decode().split(" ", 1)[0] if behaviour["cookie"] else "other"
        sock.sendto(f"{cookie} {fixture('rtpproxy-I-2.txt').split(' ', 1)[1]}".encode(), peer)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield behaviour
    thread.join(timeout=2)
    sock.close()


def test_rtpproxy_round_trip(fake_rtpproxy):
    assert live.parse_rtpproxy(live.rtpproxy("I"))["relay_sessions"] == 2


def test_rtpproxy_wrong_cookie(fake_rtpproxy):
    fake_rtpproxy["cookie"] = False
    with pytest.raises(live.Unavailable):
        live.rtpproxy("I")


def test_rtpproxy_silent(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        monkeypatch.setattr(live, "RTPPROXY", sock.getsockname())
        started = time.monotonic()
        with pytest.raises(live.Unavailable):
            live.rtpproxy("I", timeout=0.3)
        assert time.monotonic() - started < 2


# --- T-MON-3 and packaging --------------------------------------------------

ACL = SRC / "mvc/app/models/OPNsense/SBC/ACL/ACL.xml"


def acl_patterns(name: str) -> list[str]:
    node = ET.parse(ACL).getroot().find(name)
    assert node is not None, name
    return [p.text for p in node.findall("patterns/pattern")]


def allowed(patterns: list[str], url: str) -> bool:
    return any(fnmatch.fnmatchcase(url, p) for p in patterns)


def test_read_only_acl_reaches_only_the_live_view():
    readonly = acl_patterns("page-services-sbc-live")
    assert sorted(readonly) == ["api/sbc/live/*", "ui/sbc/live", "ui/sbc/live/*"]
    for url in ("ui/sbc/live", "api/sbc/live/calls", "api/sbc/live/stats", "api/sbc/live/bans"):
        assert allowed(readonly, url), url
    for url in ("ui/sbc", "ui/sbc/index", "api/sbc/settings/get", "api/sbc/settings/set",
                "api/sbc/settings/del_trunk/x", "api/sbc/service/start", "api/sbc/service/stop",
                "api/sbc/service/reconfigure", "api/sbc/service/status",
                "ui/diagnostics/log/core/sbc", "api/diagnostics/log/core/sbc/clear",
                "api/sbc/settings/outbound_block"):
        assert not allowed(readonly, url), url


def test_admin_acl_includes_live_view_and_log():
    admin = acl_patterns("page-services-sbc")
    for url in ("ui/sbc/live", "api/sbc/live/calls", "api/sbc/settings/set", "api/sbc/settings/outbound_block",
                "ui/diagnostics/log/core/sbc/x", "api/diagnostics/log/core/sbc/x"):
        assert allowed(admin, url), url


def test_widget_endpoints_follow_the_read_only_acl():
    meta = ET.parse(SRC / "www/js/widgets/Metadata/SBC.xml").getroot().find("sbc")
    assert (SRC / "www/js/widgets" / meta.findtext("filename")).is_file()
    readonly = acl_patterns("page-services-sbc-live")
    endpoints = [e.text.lstrip("/") for e in meta.findall("endpoints/endpoint")]
    assert endpoints and all(allowed(readonly, e) for e in endpoints)
    assert allowed(readonly, meta.findtext("link").lstrip("/"))


def test_menu_entries():
    urls = {e.get("url") for e in ET.parse(SRC / "mvc/app/models/OPNsense/SBC/Menu/Menu.xml").iter() if e.get("url")}
    assert {"/ui/sbc", "/ui/sbc#trunks", "/ui/sbc/live", "/ui/diagnostics/log/core/sbc"} <= urls


def core_url_match(url: str, mask: str) -> bool:
    """OPNsense core's ACL::urlMatch(): the menu shows an entry only when
    the user's ACL matches its URL. "#..." is dropped first, and a mask
    ending in "/*" also matches the URL without the slash."""
    match = mask.replace(".", "\\.").replace("*", ".*").replace("?", "\\?")
    match = re.sub(r"([/&?])\.\*$", r"(\1.*)?", match)
    url = re.sub(r"#.*$", "", url)
    return re.fullmatch(f"/{match}", url) is not None


def test_trunks_menu_entry_follows_the_settings_acl():
    # #153: the Trunks entry opens the settings page, so a read-only Live
    # user, who can't open that page, must not see it.
    admin, readonly = acl_patterns("page-services-sbc"), acl_patterns("page-services-sbc-live")
    assert any(core_url_match("/ui/sbc#trunks", m) for m in admin)
    assert any(core_url_match("/ui/sbc", m) for m in admin)
    assert not any(core_url_match("/ui/sbc#trunks", m) for m in readonly)
    assert any(core_url_match("/ui/sbc/live", m) for m in readonly)


def test_live_actions_take_no_parameters_and_log_nothing():
    conf = configparser.ConfigParser(delimiters=(":",), interpolation=None)
    conf.read(SRC / "service/conf/actions.d/actions_sbc.conf")
    for what in ("calls", "stats", "bans", "trunks", "sources"):
        action = conf[f"live.{what}"]
        assert action["command"].endswith(f"/SBC/live.py {what}")
        assert action["parameters"] == "" and action["type"] == "script_output"
        assert "message" not in action


def test_syslog_filter():
    text = (SRC / "service/templates/OPNsense/Syslog/local/sbc.conf").read_text()
    assert "filter f_local_sbc {" in text
    assert 'program("kamailio")' in text
    # The kill switch's on/off alerts come from outbound.py (#102).
    assert 'program("os-sbc")' in text
    hook = (ROOT / "src/etc/inc/plugins.inc.d/sbc.inc").read_text()
    assert "['kamailio', 'rtpproxy', 'os-sbc']" in hook
    # rtpproxy's INFO lines are per call (RES-SBC-0006 F-11).
    assert '(program("rtpproxy") and level(notice..emerg))' in text


def test_view_never_writes_html_from_data():
    for name in ("live.volt", "killswitch.volt"):
        view = (SRC / "mvc/app/views/OPNsense/SBC" / name).read_text()
        assert ".html(" not in view and "innerHTML" not in view, name
    widget = (SRC / "www/js/widgets/SBC.js").read_text()
    for field in ("caller", "callee", "trunk", "address"):
        assert field not in widget


# --- Carrier media relay (#107, ADR-SBC-0020) --------------------------------


def test_carrier_relay_adds_to_the_relay_figures():
    reply = fixture("rtpproxy-I-2.txt").split(" ", 1)[1]
    out = live.build_stats(None, None, reply, reply, True)
    assert out["carrier_relay"] == "running"
    assert out["stats"]["relay_sessions"] == 4 and out["stats"]["relay_streams"] == 8


def test_carrier_relay_not_responding_is_reported():
    reply = fixture("rtpproxy-I-2.txt").split(" ", 1)[1]
    out = live.build_stats(None, None, reply, None, True)
    assert out["carrier_relay"] == "not responding"
    assert out["stats"]["relay_sessions"] == 2


def test_no_carrier_relay_key_when_it_is_not_enabled():
    assert "carrier_relay" not in live.build_stats(None, None, None)


def test_carrier_relay_enabled_reads_setup_output(tmp_path):
    rc = tmp_path / "rtpproxy_carrier"
    assert live.carrier_relay_enabled(str(rc)) is False
    rc.write_text('rtpproxy_carrier_enable="NO"\n')
    assert live.carrier_relay_enabled(str(rc)) is False
    rc.write_text('rtpproxy_carrier_enable="YES"\nrtpproxy_carrier_ctrl_socket="udp:127.0.0.1:7723"\n')
    assert live.carrier_relay_enabled(str(rc)) is True
    # An HA pair (#108): off at boot, set up all the same.
    rc.write_text('rtpproxy_carrier_enable="NO"\nrtpproxy_carrier_sbc="YES"\n')
    assert live.carrier_relay_enabled(str(rc)) is True


def test_rtpproxy_only_talks_to_the_sbc_relays():
    with pytest.raises(ValueError):
        live.rtpproxy("I", address=("127.0.0.1", 9999))


def test_rtpproxy_carrier_round_trip(fake_rtpproxy, monkeypatch):
    monkeypatch.setattr(live, "RTPPROXY_CARRIER", live.RTPPROXY)
    assert live.parse_rtpproxy(live.rtpproxy("I", address=live.RTPPROXY_CARRIER))["relay_sessions"] == 2


def test_rtpproxy_cookie_is_new_for_every_query(monkeypatch):
    """rtpproxy replays a cached reply for a cookie seen in the last 35 s."""
    seen = []

    class Sock:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def settimeout(self, t):
            pass

        def sendto(self, data, addr):
            seen.append(data.decode().split(" ", 1)[0])

        def recv(self, n):
            return f"{seen[-1]} active sessions: 0\n".encode()

    monkeypatch.setattr(live.socket, "socket", Sock)
    live.rtpproxy("I")
    live.rtpproxy("I")
    assert len(seen) == 2 and seen[0] != seen[1]
