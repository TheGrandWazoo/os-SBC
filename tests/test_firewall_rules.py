"""T-FW-1: the automatic pf rules sbc_firewall_rules() returns (FR-SBC-MEDIA-0002).

Runs the plugin's PHP helper with the PHP CLI; skipped where PHP is not
installed (CI installs it). The helper takes plain settings, so no OPNsense
classes are needed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

INC = Path(__file__).resolve().parent.parent / "src/etc/inc/plugins.inc.d/sbc.inc"
PHP = shutil.which("php")

pytestmark = pytest.mark.skipif(PHP is None, reason="php CLI not installed")

ENABLED = {
    "enabled": "1",
    "firewall_rules": "1",
    "external_interface": "wan",
    "sip_port": "5060",
    "rtp_port_min": "10000",
    "rtp_port_max": "20000",
}


def rules(settings: dict[str, str]) -> list[dict]:
    code = (
        f"require {json.dumps(str(INC))};"
        "echo json_encode(sbc_firewall_rules(json_decode(stream_get_contents(STDIN), true)));"
    )
    out = subprocess.run([PHP, "-r", code], input=json.dumps(settings),
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_sip_and_relay_rules_when_enabled() -> None:
    sip, relay = rules(ENABLED)
    common = {"interface": "wan", "direction": "in", "ipprotocol": "inet", "to": "(self)",
              "statetype": "keep", "quick": True, "#ref": "ui/sbc"}
    assert sip == common | {"protocol": "tcp/udp", "to_port": "5060", "descr": "os-sbc: SIP"}
    assert relay == common | {"protocol": "udp", "to_port": "10000:20000", "descr": "os-sbc: media relay"}


def test_follows_interface_and_ports() -> None:
    sip, relay = rules(ENABLED | {"external_interface": "opt2", "sip_port": "5080",
                                  "rtp_port_min": "30000", "rtp_port_max": "30999"})
    assert sip["interface"] == relay["interface"] == "opt2"
    assert sip["to_port"] == "5080"
    assert relay["to_port"] == "30000:30999"


@pytest.mark.parametrize("change", [
    {"enabled": "0"},
    {"firewall_rules": "0"},
    {"external_interface": ""},
    {"sip_port": "5060; pass all"},
    {"rtp_port_max": "20000 any"},
])
def test_no_rules(change: dict[str, str]) -> None:
    assert rules(ENABLED | change) == []


# --- Carrier media relay (#107, ADR-SBC-0020) --------------------------------

CARRIER = ENABLED | {"carrier_rtp_port_min": "21000", "carrier_rtp_port_max": "21999"}


def test_no_carrier_rule_without_media_networks() -> None:
    assert len(rules(CARRIER)) == 2
    assert len(rules(CARRIER | {"media_networks": []})) == 2


def test_carrier_range_open_to_the_media_networks_only() -> None:
    rule = rules(CARRIER | {"media_networks": ["203.0.113.0/26", "198.51.100.14", "203.0.113.0/26"]})[2]
    assert rule["protocol"] == "udp"
    assert rule["to_port"] == "21000:21999"
    # One source list, duplicates removed; OPNsense makes one pf rule each.
    assert rule["from"] == "203.0.113.0/26,198.51.100.14"
    assert rule["interface"] == "wan" and rule["to"] == "(self)" and rule["quick"] is True
    assert rule["descr"] == "os-sbc: carrier media relay"


@pytest.mark.parametrize("bad", ["any", "203.0.113.0/26 any", "(self)", "203.0.113.0/26,any", ""])
def test_carrier_sources_are_only_ipv4_networks(bad: str) -> None:
    out = rules(CARRIER | {"media_networks": [bad, "198.51.100.14"]})
    assert out[2]["from"] == "198.51.100.14"
    assert len(rules(CARRIER | {"media_networks": [bad]})) == 2


def test_no_carrier_rule_with_a_bad_range_or_rules_off() -> None:
    nets = {"media_networks": ["198.51.100.14"]}
    assert len(rules(CARRIER | nets | {"carrier_rtp_port_max": "21999 any"})) == 2
    assert rules(CARRIER | nets | {"firewall_rules": "0"}) == []


# --- SIP over TLS (#105, ADR-SBC-0021 D-9) -----------------------------------


def test_tls_rule_only_while_tls_is_on() -> None:
    assert len(rules(ENABLED | {"tls_port": "5061"})) == 2
    assert len(rules(ENABLED | {"tls_enabled": "0", "tls_port": "5061"})) == 2
    tls = rules(ENABLED | {"tls_enabled": "1", "tls_port": "5061"})[2]
    assert tls["protocol"] == "tcp"
    assert tls["to_port"] == "5061"
    assert tls["descr"] == "os-sbc: SIP over TLS"
    assert "from" not in tls  # phones connect from anywhere, as for SIP


def test_tls_rule_needs_a_plain_port() -> None:
    assert len(rules(ENABLED | {"tls_enabled": "1", "tls_port": "5061 any"})) == 2
    assert len(rules(ENABLED | {"tls_enabled": "1"})) == 2


def test_tls_and_carrier_rules_together() -> None:
    out = rules(CARRIER | {"tls_enabled": "1", "tls_port": "5061", "media_networks": ["203.0.113.0/26"]})
    assert [r["descr"] for r in out] == ["os-sbc: SIP", "os-sbc: media relay", "os-sbc: SIP over TLS",
                                         "os-sbc: carrier media relay"]
