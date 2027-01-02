"""Trunk health in the templates (T-TRK-1, #188, ADR-SBC-0024).

The SBC pings each UDP and TCP trunk with Probe on through Kamailio's
dispatcher. These tests keep the decisions that the template text alone can
show. check-templates.sh renders the fixtures and runs `kamailio -c`, and
check-service.sh (I-TRK-8) brings a trunk down and up for real.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "src/opnsense/service/templates/OPNsense/SBC"
CFG = (TEMPLATES / "kamailio.cfg").read_text()
DSLIST = (TEMPLATES / "dispatcher-list").read_text()


def reply_codes() -> list[str]:
    match = re.search(r'modparam\("dispatcher", "ds_ping_reply_codes", "([^"]*)"\)', CFG)
    assert match, "ds_ping_reply_codes not set"
    return match.group(1).split(";")


def block(start: str) -> str:
    i = CFG.index(start)
    return CFG[i:CFG.index("\n}\n", i)]


def test_the_list_file_is_a_target_and_the_module_loads_only_with_it():
    assert "dispatcher-list:/usr/local/etc/kamailio/dispatcher.list" in (TEMPLATES / "+TARGETS").read_text()
    module = CFG.index('loadmodule "dispatcher.so"')
    guard = CFG.rindex("{% if health_on %}", 0, module)
    assert CFG.index("{% endif %}", guard) > module
    assert 'modparam("dispatcher", "list_file", "/usr/local/etc/kamailio/dispatcher.list")' in CFG
    assert "{% set health_on = probed|length > 0 and pbx_ip != '' %}" in CFG


def test_any_carrier_reply_counts_except_the_ones_kamailio_makes_itself():
    # ADR-SBC-0024 point 2: tm answers a timeout with 408 and a failed send
    # with 477 or a 5xx, and dispatcher can't tell them from the carrier's.
    codes = reply_codes()
    assert "class=4" not in codes and "class=5" not in codes
    assert "code=408" not in codes and "code=477" not in codes and "code=478" not in codes
    assert not [c for c in codes if c.startswith("code=5")]
    assert "class=3" in codes and "class=6" in codes
    for code in ("400", "401", "403", "404", "405", "407", "420", "481", "486", "488"):
        assert f"code={code}" in codes
    assert all(re.fullmatch(r"(class=[36]|code=4[0-9]{2})", c) for c in codes)


def test_pings_carry_only_the_public_identity():
    assert 'modparam("dispatcher", "ds_ping_from", "sip:os-sbc@SBC_EXT_ADV")' in CFG
    assert re.search(r'^listen=udp:SBC_EXT_IP:\{\{ sip_port \}\} advertise SBC_EXT_ADV:\{\{ sip_port \}\} name "sbc_wan_udp"$',
                     CFG, re.MULTILINE)
    assert re.search(r'^listen=tcp:SBC_EXT_IP:\{\{ sip_port \}\} advertise SBC_EXT_ADV:\{\{ sip_port \}\} name "sbc_wan_tcp"$',
                     CFG, re.MULTILINE)
    assert "sockname=sbc_wan_{{ transport }}" in DSLIST
    # The LAN listeners are never named, so no ping can leave from them.
    assert not re.search(r"^listen=(udp|tcp):(SBC_INT_IP|\{\{ carrier_ip \}\}).* name ", CFG, re.MULTILINE)


def test_timing_comes_from_the_settings_with_defaults():
    for name, default, low, high in (("health_interval", "30", 5, 3600), ("health_down_after", "3", 1, 20),
                                     ("health_up_after", "1", 1, 20)):
        assert f"general.{name}|default('{default}')" in CFG
        assert f"{low} <= {name}|int <= {high} else '{default}'" in CFG
    assert 'modparam("dispatcher", "ds_ping_interval", {{ health_interval }})' in CFG
    assert 'modparam("dispatcher", "ds_probing_threshold", {{ health_down_after }})' in CFG
    assert 'modparam("dispatcher", "ds_inactive_threshold", {{ health_up_after }})' in CFG
    assert 'modparam("dispatcher", "ds_probing_mode", 1)' in CFG


def test_tls_trunks_are_never_probed_and_say_so_at_start():
    # ADR-SBC-0024 point 4: a ping can't carry the trunk's TLS profile.
    assert "trunk.probe == '1' and trunk.transport != 'tls'" in CFG
    assert "transport != 'tls'" in DSLIST
    init = block("event_route[htable:mod-init] {")
    assert "{% for trunk in tls_unprobed %}" in init
    assert "is not probed: a ping can't use the trunk's TLS settings" in init


def test_the_list_file_writes_only_checked_values():
    assert "address is regex_match(re_ipv4) or address is regex_match(re_host)" in DSLIST
    assert "port if port is regex_match(re_digits)" in DSLIST
    assert "uuid if uuid is regex_match(re_uuid)" in DSLIST
    assert "trunk.probe|default('1')|string != '0'" in DSLIST
    lines = [line for line in DSLIST.splitlines() if line.startswith("1 sip:")]
    assert lines == [("1 sip:{{ address|lower }}:{{ port }}{{ ';transport=tcp' if transport == 'tcp' else '' }}"
                      " 0 0 duid={{ uuid }};sockname=sbc_wan_{{ transport }}")]


def test_state_changes_alert_per_trunk_from_the_uri_itself():
    # $rd and $rp can hold the previous event's trunk (seen on Kamailio 6.0).
    trunk = block("route[HEALTH_TRUNK] {")
    assert "$(ru{uri.host})" in trunk and "$(ru{uri.port})" in trunk
    for event, kind in (("dst-down", "trunk-down"), ("dst-up", "trunk-up")):
        body = block(f"event_route[dispatcher:{event}] {{")
        assert "route(HEALTH_TRUNK);" in body and f'$var(alert_kind) = "{kind}";' in body
        assert "route(ALERT);" in body
        assert "$rd" not in body and "$rp" not in body


def test_pbx_qualify_follows_health_only_when_asked():
    # Point 11: off by default; only when every trunk is probed; no answer
    # while every trunk is down, or 503 when chosen.
    assert ("{% set health_qualify = health_on and unprobed == 0 and "
            "general.health_qualify|default('0')|string == '1' %}") in CFG
    pbx = CFG[CFG.index("route[FROM_PBX] {"):CFG.index("record_route();", CFG.index("route[FROM_PBX] {"))]
    gate = pbx[pbx.index("{% if health_qualify %}"):pbx.index('sl_send_reply("200", "OK");')]
    assert 'if (!ds_is_active("1")) {' in gate
    assert gate.index("{%   if health_qualify_503 %}") < gate.index('sl_send_reply("503", "No trunk is answering");')
    assert gate.rstrip().endswith("{% endif %}")
    assert "exit;" in gate


def test_calls_never_depend_on_trunk_health():
    # Point 9: only the PBX's qualify reads the state.
    assert CFG.count("ds_is_active") == 1
    for name in ("ds_select", "ds_mark_dst", "ds_next_dst"):
        assert name not in CFG


def test_model_has_the_settings_and_a_migration():
    model = ROOT / "src/opnsense/mvc/app/models/OPNsense/SBC"
    xml = (model / "SBC.xml").read_text()
    assert "<version>1.14.0</version>" in xml
    assert (model / "Migrations/M1_14_0.php").exists()
    assert re.search(r'<probe type="BooleanField">\s*<Default>1</Default>', xml)
    assert re.search(r'<health_qualify type="BooleanField">\s*<Default>0</Default>', xml)
    assert re.search(r'<health_qualify_down type="OptionField">\s*<Default>drop</Default>', xml)
    for name, default in (("health_interval", "30"), ("health_down_after", "3"), ("health_up_after", "1")):
        assert re.search(rf'<{name} type="IntegerField">\s*<Default>{default}</Default>', xml), name
