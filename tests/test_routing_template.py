"""In-dialog routing from the WAN (DES-SBC-0001 section 4.2).

#122: a phone with an outbound proxy set sends its ACK for the PBX's 401
with our Route and the original R-URI. That ACK must go to tm, which
absorbs it, and must never be answered; anything else from the WAN inside
a dialog that doesn't go to the PBX still gets 403. The behaviour itself
is I-SEC-11 in the CI service test.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "src/opnsense/service/templates/OPNsense/SBC/kamailio.cfg"


def withindlg() -> str:
    text = TEMPLATE.read_text()
    match = re.search(r"^route\[WITHINDLG\] \{\n(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    assert match, "route[WITHINDLG] not found"
    return match.group(1)


def wan_check() -> str:
    body = withindlg()
    start = body.index('if ($var(nh) != "{{ pbx_ip }}") {')
    return body[start:body.index("} else {", start)]


def test_ack_towards_another_host_goes_to_tm_and_is_never_answered():
    check = wan_check()
    ack = check[check.index('if (is_method("ACK")) {'):check.index('xlog("L_WARN", "os-sbc: in-dialog $rm')]
    assert "t_check_trans();" in ack
    assert "exit;" in ack
    assert "sl_send_reply" not in ack
    assert "t_relay" not in ack and "route(RELAY)" not in ack


def test_other_methods_towards_another_host_still_get_403():
    check = wan_check()
    assert check.index('if (is_method("ACK")) {') < check.index('sl_send_reply("403", "Forbidden");')
    assert 'os-sbc: in-dialog $rm from $si:$sp towards $var(nh) refused' in check


# --- #131: Contact parameter rewrites never feed re.subst an empty string ----


def test_contact_parameter_rewrites_use_the_sentinel():
    text = TEMPLATE.read_text()
    # The old chained form failed (ERROR lval_assign) when a step left "".
    assert "{uri.params}{re.subst" not in text
    assert text.count('$var(ps) = "x;" + $(var(cu){uri.params});') == 2
    assert text.count("if ($(var(cu){uri.params}{s.len}) > 0) {") == 2
    # Contacts in REG_CONTACT and REG_REPLY, To in HIDE_HOSTS (#104).
    assert text.count('$var(ps) = "x;" + $(tu{uri.params});') == 1
    assert text.count('if ($var(ps) != "x") {') == 3
    assert text.count("$vn(up) = $(var(ps){s.substr,2,0});") == 2


# --- #104: topology hiding (DES-SBC-0001 4.7, ADR-SBC-0018) -----------------
# The behaviour is I-SEC-2 in the CI service test; these check the wiring.


def route(name: str) -> str:
    text = TEMPLATE.read_text()
    # The last one: with no PBX address, a stub request_route comes first.
    found = re.findall(rf"^{re.escape(name)} \{{\n(.*?)^\}}", text, re.MULTILINE | re.DOTALL)
    assert found, f"{name} not found"
    return found[-1]


def test_topology_modules_and_settings():
    text = TEMPLATE.read_text()
    for module in ("uac", "topos", "topos_htable"):
        assert f'loadmodule "{module}.so"' in text
    assert text.index('loadmodule "rr.so"') < text.index('loadmodule "uac.so"')
    assert text.index('loadmodule "htable.so"') < text.index('loadmodule "topos_htable.so"')
    assert 'modparam("rr", "append_fromtag", 1)' in text
    assert 'modparam("uac", "restore_mode", "auto")' in text
    assert 'modparam("topos", "storage", "htable")' in text
    assert 'modparam("topos", "branch_expire", 180)' in text
    assert 'modparam("topos", "dialog_expire", 180)' in text
    # Longer than dialog's default_timeout, so an answered call keeps its record.
    assert "topos_dialog=>size=8;autoexpire=25200;" in text
    assert 'modparam("dialog", "default_timeout", 21600)' in text
    # No event routes: topos strips both sides (RES-SBC-0010 F-2).
    assert "event_route[topos:" not in text


def test_every_initial_request_is_record_routed():
    for name in ("route[FROM_WAN]", "route[FROM_PBX]"):
        body = route(name)
        assert "record_route();" in body
        assert 'is_method("INVITE|SUBSCRIBE")' not in body


def test_hosts_are_hidden_before_the_request_is_routed():
    body = route("route[FROM_PBX]")
    assert body.index("route(HIDE_HOSTS);") < body.index("route(TO_PHONE);")
    assert body.index("route(HIDE_HOSTS);") < body.index("route(TO_TRUNK);")
    hide = route("route[HIDE_HOSTS]")
    assert hide.count("uac_replace_from(") == 1 and hide.count("uac_replace_to(") == 1
    assert '"SBC_EXT_ADV"' in hide
    for header in ("P-Asserted-Identity", "Diversion", "History-Info"):
        assert header not in hide
    internal = route("route[INTERNAL_HOST]")
    for net in ("127.0.0.0/8", "100.64.0.0/10", "169.254.0.0/16"):
        assert net in internal
    assert "is_ip_rfc1918(" in internal


def test_pbx_product_name_is_replaced_both_ways():
    request = route("request_route")
    lan = request[request.index('if ($Ri == "SBC_INT_IP") {'):request.index("} else {")]
    assert "route(PBX_UA);" in lan
    assert 'append_hf("User-Agent: os-sbc\\r\\n");' in route("route[PBX_UA]")
    reply = route("reply_route")
    assert 'if ($si == "{{ pbx_ip }}") {' in reply
    assert 'append_hf("Server: os-sbc\\r\\n");' in reply
    assert 'append_hf("User-Agent: os-sbc\\r\\n");' in reply


def test_sdp_session_name_follows_every_lan_side_rtpproxy_call():
    text = TEMPLATE.read_text()
    assert text.count('rtpproxy_manage("ie");') == 2
    assert text.count('rtpproxy_manage("ie");\n') == text.count('rtpproxy_manage("ie");\n        route(SDP_NAME);\n') + \
        text.count('rtpproxy_manage("ie");\n            route(SDP_NAME);\n')
    assert text.count("route(SDP_NAME);") == 2
    # No "s" flag: it turns off REG_NEWLINE, and ^ then matches only at v=0 (CI, #104).
    assert 'subst_body("/^s=[^[:cntrl:]]*/s=-/");' in route("route[SDP_NAME]")


def test_requests_to_carriers_leave_from_the_wan_socket():
    # mhomed alone sent them from the LAN socket in CI (#104).
    assert "force_send_socket(udp:SBC_EXT_IP:{{ sip_port }});" in route("route[WAN_SOCKET]")
    to_trunk = route("route[TO_TRUNK]")
    assert to_trunk.count("route(TRUNK_OUT);\n        route(WAN_SOCKET);\n        route(MEDIA);") == 2
    lan = withindlg()[withindlg().index("} else {"):]
    assert 'else if ($dlg_var(sbc_dir) == "trunk-in" || $dlg_var(sbc_dir) == "trunk-out") {' in lan
    assert lan.index("route(WAN_SOCKET);") < lan.index("route(RELAY);")
