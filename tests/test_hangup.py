"""Ending calls before the SBC stops (#120, DES-SBC-0001 section 2.2).

T-SVC-3: hangup.py ends answered calls with dlg.end_dlg and ringing ones
with tm.cancel (the CSeq number as a string), leaves state 5 alone, waits
for the calls to clear for at most 2 seconds, does nothing when Kamailio
doesn't answer, and never sends a value that fails validation. The replies
are the recorded ones in tests/fixtures/live (RES-SBC-0006, RES-SBC-0009).
Plus the places that call it: sbc.sh stop and the Kamailio template.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "src/opnsense/scripts/OPNsense/SBC"
FIXTURES = ROOT / "tests/fixtures/live"
TEMPLATE = ROOT / "src/opnsense/service/templates/OPNsense/SBC/kamailio.cfg"

sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("hangup", SCRIPTS / "hangup.py")
hangup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hangup)
Unavailable = hangup.live.Unavailable


def fixture(name: str) -> list:
    return json.loads((FIXTURES / name).read_text())["result"]


# --- What to send ------------------------------------------------------------


@pytest.mark.parametrize("name, expected", [
    ("dlg-list-empty.json", []),
    ("dlg-list-two.json", [("dlg.end_dlg", (105, 11073)), ("dlg.end_dlg", (3875, 4784))]),
    # An INVITE the PBX challenged leaves a state-5 record (RES-SBC-0009 F-12).
    ("dlg-list-phone-in.json", [("dlg.end_dlg", (2533, 9898))]),
    ("dlg-list-ending.json", [("dlg.end_dlg", (105, 11073))]),
    # Ringing: tm.cancel, CSeq number alone and as text (F-10).
    ("dlg-list-early.json", [("tm.cancel", ("10f631d1da8300f0@pbx", "1"))]),
    ("dlg-list-trunk-out.json", [("tm.cancel", ("be448ef384eb49ea8a557227aff8158f", "1"))]),
])
def test_plan_from_recorded_replies(name, expected):
    assert hangup.plan(fixture(name)) == expected


def hostile(**changes) -> list:
    dialog = copy.deepcopy(fixture("dlg-list-early.json")[0])
    for key, value in changes.items():
        if key == "cseq":
            dialog["caller"]["cseq"] = value
        else:
            dialog[key] = value
    return [dialog]


@pytest.mark.parametrize("changes", [
    {"call-id": "a b"},                       # a space
    {"call-id": "abc\r\nVia: x"},             # a line break
    {"call-id": "x" * 256},                   # too long
    {"call-id": ""},
    {"call-id": 42},
    {"call-id": "caf\u00e9@pbx"},             # not ASCII
    {"cseq": "1 INVITE"},                     # matches nothing (F-10)
    {"cseq": "-1"},
    {"cseq": "1e3"},
    {"cseq": "\u0661"},                       # an Arabic-Indic digit
    {"cseq": None},
    {"cseq": "12345678901"},                  # more than 10 digits
])
def test_ringing_call_with_a_bad_value_is_left_alone(changes):
    assert hangup.plan(hostile(**changes)) == []


@pytest.mark.parametrize("entry, ident", [("1", "x"), (-1, 5), (True, 5), (1.5, 2), (None, 3)])
def test_answered_call_with_bad_numbers_is_left_alone(entry, ident):
    dialog = dict(fixture("dlg-list-two.json")[0], h_entry=entry, h_id=ident)
    assert hangup.plan([dialog]) == []


def test_numbers_given_as_digits_are_sent_as_numbers():
    dialog = dict(fixture("dlg-list-two.json")[0], h_entry="105", h_id="11073", state="4")
    assert hangup.plan([dialog]) == [("dlg.end_dlg", (105, 11073))]


@pytest.mark.parametrize("result", [None, "garbage", {"h_entry": 1}, [None, "x", 3]])
def test_unreadable_list_sends_nothing(result):
    assert hangup.plan(result) == []
    assert hangup.calls_up(result) == 0


# --- Ending and waiting --------------------------------------------------------


class Kamailio:
    """A stand-in for live.rpc: dlg.list answers from a script of replies."""

    def __init__(self, lists, fail=None):
        self.lists = list(lists)
        self.fail = fail or {}
        self.sent = []
        self.now = 0.0

    def rpc(self, method, params=(), timeout=None, allowed=None):
        assert (method, tuple(params)) in allowed, "only the exact call is allowed"
        assert len(allowed) == 1
        self.sent.append((method, tuple(params)))
        if method in self.fail:
            raise Unavailable(self.fail[method])
        if method == "dlg.list":
            if isinstance(self.lists[0], Exception):
                raise self.lists.pop(0)
            return self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]
        return "Ok" if method == "dlg.end_dlg" else "branches remaining (waiting for timeout)"

    def sleep(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now


@pytest.fixture
def logged(monkeypatch):
    lines = []
    monkeypatch.setattr(hangup, "log", lambda line, priority: lines.append((priority, line)))
    return lines


def run(k: Kamailio, **kw) -> dict:
    return hangup.end_calls(rpc=k.rpc, sleep=k.sleep, clock=k.clock, **kw)


def test_ends_answered_and_ringing_calls_then_waits_for_them(logged):
    calls = fixture("dlg-list-two.json")
    ringing = copy.deepcopy(fixture("dlg-list-early.json")[0])
    ringing["h_entry"] = 7
    k = Kamailio([calls + [ringing], calls[:1], []])
    assert run(k) == {"status": "ok", "ended": 3, "left": 0}
    assert k.sent == [
        ("dlg.list", ()),
        ("dlg.end_dlg", (105, 11073)),
        ("dlg.end_dlg", (3875, 4784)),
        ("tm.cancel", ("10f631d1da8300f0@pbx", "1")),
        ("dlg.list", ()),
        ("dlg.list", ()),
    ]
    assert logged == [(hangup.syslog.LOG_NOTICE, "os-sbc: ended 3 calls before stopping the SBC")]


def test_one_call_is_singular(logged):
    k = Kamailio([fixture("dlg-list-phone-in.json"), []])
    assert run(k)["ended"] == 1
    assert logged[0][1] == "os-sbc: ended 1 call before stopping the SBC"


def test_no_calls_sends_and_logs_nothing(logged):
    k = Kamailio([fixture("dlg-list-ending.json")[1:]])   # only a state-5 record
    assert run(k) == {"status": "ok", "ended": 0, "left": 0}
    assert k.sent == [("dlg.list", ())]
    assert logged == []


def test_waits_at_most_two_seconds(logged):
    still = fixture("dlg-list-two.json")
    k = Kamailio([still])
    result = run(k)
    assert result == {"status": "ok", "ended": 2, "left": 2}
    assert k.now >= hangup.WAIT
    assert k.now < hangup.WAIT + 2 * hangup.POLL
    assert logged[0][1] == "os-sbc: ended 2 calls before stopping the SBC; 2 still up"


def test_kamailio_not_answering_does_nothing(logged):
    k = Kamailio([Unavailable("ENXIO")])
    assert run(k) == {"status": "ok", "ended": 0, "left": None}
    assert logged == []


def test_a_refused_call_does_not_stop_the_others(logged):
    k = Kamailio([fixture("dlg-list-two.json") + fixture("dlg-list-early.json"), []],
                 fail={"dlg.end_dlg": "error reply"})
    assert run(k)["ended"] == 1
    assert ("tm.cancel", ("10f631d1da8300f0@pbx", "1")) in k.sent


def test_a_stuck_kamailio_is_not_waited_for_call_by_call(logged):
    k = Kamailio([fixture("dlg-list-two.json")], fail={"dlg.end_dlg": "no reply"})
    assert run(k) == {"status": "ok", "ended": 0, "left": 2}
    assert [m for m, _ in k.sent].count("dlg.end_dlg") == 1


def test_list_unreadable_while_waiting(logged):
    k = Kamailio([fixture("dlg-list-two.json"), Unavailable("no reply")])
    assert run(k) == {"status": "ok", "ended": 2, "left": None}


def test_main_prints_json_and_never_fails(monkeypatch, capsys, logged):
    monkeypatch.setattr(hangup.live, "rpc", Kamailio([Unavailable("ENOENT")]).rpc)
    assert hangup.main([]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "ended": 0, "left": None}


# --- Where it is used ------------------------------------------------------------


def test_sbc_stop_ends_calls_before_stopping_kamailio():
    text = (SCRIPTS / "sbc.sh").read_text()
    stop = text[text.index("sbc_stop()"):]
    stop = stop[:stop.index("\n}\n")]
    assert "HANGUP=/usr/local/opnsense/scripts/OPNsense/SBC/hangup.py" in text
    assert stop.index('"${HANGUP}"') < stop.index('"${RCD}/kamailio" onestop')
    assert '"${HANGUP}" > /dev/null 2>&1 || true' in stop   # never fails the stop


def test_template_stores_the_phone_alias_before_the_dialog():
    text = TEMPLATE.read_text()
    from_wan = text[text.index("route[FROM_WAN] {"):]
    from_wan = from_wan[:from_wan.index("\n}\n")]
    assert from_wan.count("set_contact_alias();") == 1
    assert from_wan.index("set_contact_alias();") < from_wan.index("route(DLG_START);")


def test_template_removes_the_relay_session_of_its_own_bye():
    text = TEMPLATE.read_text()
    match = re.search(r"event_route\[tm:local-request\] \{(.*?)\n\}", text, re.DOTALL)
    assert match
    assert 'is_method("BYE") && $rd != "{{ pbx_ip }}"' in match.group(1)
    assert "unforce_rtp_proxy();" in match.group(1)


def test_helper_is_executable_python():
    assert (SCRIPTS / "hangup.py").read_text().startswith("#!/usr/local/bin/python3\n")
