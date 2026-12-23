"""The outbound kill switch helper (#102, DES-SBC-0004 section 6).

T-FRAUD-4: outbound.py sends only the fixed JSON-RPC calls, sends the value
as a number (jsonrpcs stores the text "1" as 0), reports whether Kamailio
took it, and logs one "os-sbc ALERT kill-switch" line either way. Plus the
configd action and the API endpoint's ACL.
"""

from __future__ import annotations

import configparser
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "src/opnsense/scripts/OPNsense/SBC"
SRC = ROOT / "src/opnsense"

sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("outbound", SCRIPTS / "outbound.py")
outbound = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outbound)


@pytest.fixture
def kamailio(monkeypatch):
    """A stand-in for live.rpc holding the flag; records requests and log lines."""
    state = {"flag": 0, "requests": [], "log": [], "takes": True, "up": True}

    def rpc(method, params=(), timeout=None, allowed=outbound.live.ALLOWED):
        if (method, tuple(params)) not in allowed:
            raise ValueError(method)
        if not state["up"]:
            raise outbound.live.Unavailable("no FIFO")
        state["requests"].append((method, tuple(params)))
        if method == "htable.seti":
            if state["takes"]:
                state["flag"] = params[2]
            return "Ok. Key set to new value."
        return {"item": {"name": "outbound_block", "value": state["flag"], "flags": 0, "expire": "NEVER"}}

    monkeypatch.setattr(outbound.live, "rpc", rpc)
    monkeypatch.setattr(outbound, "log", lambda line, priority: state["log"].append((priority, line)))
    return state


def test_on_then_off(kamailio, capsys):
    assert outbound.main(["on"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "outbound_block": "on", "applied": True}
    assert kamailio["requests"] == [("htable.seti", ("sbcctl", "outbound_block", 1)),
                                    ("htable.get", ("sbcctl", "outbound_block"))]
    assert kamailio["log"] == [(outbound.syslog.LOG_ALERT,
                                "os-sbc ALERT kill-switch: on, outbound trunk calls are blocked, except emergency numbers")]
    outbound.main(["off"])
    assert json.loads(capsys.readouterr().out)["applied"] is True
    assert kamailio["flag"] == 0
    assert kamailio["log"][-1][1] == "os-sbc ALERT kill-switch: off, outbound trunk calls are allowed again"


def test_value_is_sent_as_a_number(kamailio):
    outbound.apply("on")
    value = kamailio["requests"][0][1][2]
    assert value == 1 and type(value) is int


def test_not_applied_when_kamailio_is_stopped(kamailio):
    kamailio["up"] = False
    assert outbound.apply("on") == {"status": "ok", "outbound_block": "on", "applied": False}
    (priority, line), = kamailio["log"]
    assert priority == outbound.syslog.LOG_ALERT
    assert line.startswith("os-sbc ALERT kill-switch: on saved, not applied")


def test_not_applied_when_the_value_does_not_hold(kamailio):
    kamailio["takes"] = False
    assert outbound.apply("on")["applied"] is False


@pytest.mark.parametrize("value", ["", "ON", "1", "true", "on;", "off off", "--help"])
def test_only_on_or_off(kamailio, value):
    with pytest.raises(SystemExit):
        outbound.main([value])
    assert kamailio["requests"] == [] and kamailio["log"] == []


def test_allow_list_is_the_flag_only():
    assert outbound.ALLOWED == {
        ("htable.seti", ("sbcctl", "outbound_block", 1)),
        ("htable.seti", ("sbcctl", "outbound_block", 0)),
        ("htable.get", ("sbcctl", "outbound_block")),
    }
    with pytest.raises(ValueError):
        outbound.live.rpc("htable.seti", ("ipban", "198.51.100.66", 1), allowed=outbound.ALLOWED)


def test_configd_action():
    conf = configparser.ConfigParser(delimiters=(":",), interpolation=None)
    conf.read(SRC / "service/conf/actions.d/actions_sbc.conf")
    action = conf["outbound"]
    assert action["command"].endswith("/SBC/outbound.py")
    assert action["parameters"] == "%s" and action["type"] == "script_output"


def test_setting_is_not_on_the_settings_form():
    # Only the endpoint changes it, so every change is applied and logged.
    form = (SRC / "mvc/app/controllers/OPNsense/SBC/forms/general.xml").read_text()
    assert "outbound_block" not in form
