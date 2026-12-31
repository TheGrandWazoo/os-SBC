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
    lan = request[request.index('if ({{ on_lan }}) {'):request.index("} else {")]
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
    assert to_trunk.count("route(TRUNK_OUT);\n        route(WAN_SOCKET);\n        route(IDENTITY_TO_TRUNK);\n        route(MEDIA);") == 2
    lan = withindlg()[withindlg().index("} else {"):]
    assert 'else if ($dlg_var(sbc_dir) == "trunk-in" || $dlg_var(sbc_dir) == "trunk-out") {' in lan
    assert lan.index("route(WAN_SOCKET);") < lan.index("route(RELAY);")


# --- #150: emergency numbers (DES-SBC-0004 section 2) -----------------------
# The behaviour is in tests/check_fraud.sh (CI); these check the wiring.


def test_nanp_emergency_numbers_match_with_1_and_plus_1_only():
    body = route("route[FRAUD_POLICY]")
    assert ('if ($var(num) == "{{ number }}" || $var(num) == "1{{ number }}" '
            '|| $var(num) == "+1{{ number }}") {') in body
    # The other plan keeps the exact match.
    assert '    if ($var(num) == "{{ number }}") {\n' in body
    # Matching happens before the kill switch and every limit.
    assert body.index("$var(emergency) = 1;") < body.index("$sht(sbcctl=>outbound_block)")


def test_every_emergency_call_alerts_once_unless_turned_off():
    text = TEMPLATE.read_text()
    assert ("{% set emergency_alert = '0' if general.emergency_alert|default('1')|string == '0' "
            "else '1' %}") in text
    policy = route("route[FRAUD_POLICY]")
    assert "{%   if emergency_alert == '1' %}\n        route(EMERGENCY_ALERT);" in policy
    alert = route("route[EMERGENCY_ALERT]")
    assert 'if (!is_method("INVITE")) {' in alert
    # One alert per call: keyed on the Call-ID, not the trunk.
    assert "$var(alert_key) = $ci;" in alert
    assert "route(ALERT);" in alert


def test_location_for_emergency_calls_is_never_removed():
    # Kari's Law and RAY BAUM'S: the PBX's Geolocation header and PIDF-LO
    # body must reach the carrier. Only s= lines of a body are rewritten.
    code = [line for line in TEMPLATE.read_text().splitlines() if not line.lstrip().startswith("#")]
    assert not [line for line in code if "geolocation" in line.lower()]
    assert route("route[SDP_NAME]").strip() == 'subst_body("/^s=[^[:cntrl:]]*/s=-/");'


# --- #146: identity headers (ADR-SBC-0019, DES-SBC-0001 4.7) -----------------
# The behaviour is I-SEC-2 in the CI service test; these check the wiring.

IDENTITY = ("P-Asserted-Identity", "P-Preferred-Identity")


def test_identity_headers_are_removed_toward_phones():
    body = route("route[IDENTITY_TO_PHONE]")
    for header in IDENTITY:
        assert f'remove_hf("{header}");' in body
    assert "append_hf" not in body
    pbx = route("route[FROM_PBX]")
    phone = pbx[pbx.index("route(TO_PHONE);"):pbx.index("route(TO_TRUNK);")]
    assert "route(IDENTITY_TO_PHONE);" in phone


def test_identity_hosts_are_rewritten_toward_carriers():
    body = route("route[IDENTITY_TO_TRUNK]")
    # Rendered once per header by the Jinja loop.
    assert "{% for name in ['P-Asserted-Identity', 'P-Preferred-Identity'] %}" in body
    assert 'remove_hf("{{ name }}");' in body and 'append_hf("$var(id_out)");' in body
    uri = route("route[IDENTITY_URI]")
    assert "route(INTERNAL_HOST);" in uri and '"SBC_EXT_ADV"' in uri
    assert '!= "sip:"' in uri and '!= "sips:"' in uri
    trunk = route("route[TO_TRUNK]")
    assert trunk.count("route(WAN_SOCKET);\n        route(IDENTITY_TO_TRUNK);") == 2


def test_identity_loops_stay_under_kamailios_limit():
    # Kamailio stops a while loop after 100 rounds (max_while_loops).
    hosts = route("route[IDENTITY_HOSTS]")
    assert hosts.count("while ($var(id_k) < 10 && ") == 2
    assert route("route[IDENTITY_TO_TRUNK]").count("if ($var(id_n) > 10) {") == 1


def test_in_dialog_and_cancel_requests_from_the_pbx_get_the_identity_rules():
    lan = withindlg().split("} else {", 1)[1]
    assert "route(TO_PHONE);\n                route(IDENTITY_TO_PHONE);" in lan
    assert "route(WAN_SOCKET);\n                route(IDENTITY_TO_TRUNK);" in lan
    # Anything not known to be a carrier call is treated as a phone.
    assert lan.count("route(IDENTITY_TO_PHONE);") == 2
    request = route("request_route")
    cancel = request[request.index('if (is_method("CANCEL")) {'):request.index("if (has_totag()) {")]
    assert "route(IDENTITY_TO_PHONE);" in cancel and "route(IDENTITY_TO_TRUNK);" in cancel


def test_pbx_replies_get_the_identity_rules_by_where_the_request_came_from():
    relay = route("route[RELAY]")
    assert 't_on_reply("PBX_REPLY");' in relay
    assert "route(TRUNK_SOURCE);" in relay and "setflag(FLT_FROM_TRUNK);" in relay
    assert "#!define FLT_FROM_TRUNK 1" in TEMPLATE.read_text()
    reply = route("route[REPLY_IDENTITY]")
    assert 'if ($si != "{{ pbx_ip }}") {' in reply
    assert "isflagset(FLT_FROM_TRUNK)" in reply
    for name in ("onreply_route[PBX_REPLY]", "onreply_route[MANAGE_REPLY]", "onreply_route[REG_REPLY]"):
        assert route(name).lstrip().startswith("route(REPLY_IDENTITY);")


# --- #152: TCP fallback toward the PBX (DES-SBC-0001 4.6) -------------------
# The behaviour is in .github/scripts/check-service.sh (CI); these check the
# wiring: the switch is per message, and only on requests to the PBX.


def test_large_requests_to_the_pbx_switch_to_tcp_only():
    text = TEMPLATE.read_text()
    assert re.search(r"^udp_mtu=1300$", text, re.MULTILINE)
    # Never the global switch: carriers and phones stay on UDP.
    assert not re.search(r"^udp_mtu_try_proto\s*=", text, re.MULTILINE)
    assert text.count("udp_mtu_try_proto(TCP);") == 2
    sock = route("route[PBX_SOCKET]")
    assert sock.count("udp_mtu_try_proto(TCP);") == 2
    for host in ("SBC_INT_IP", "{{ carrier_ip }}"):
        # Over UDP the switch finds the TCP listener on the same address
        # and port; without a forced socket TCP would leave from the WAN one.
        assert f"force_send_socket(udp:{host}:{{{{ sip_port }}}});\n" in sock
        assert f"force_send_socket(tcp:{host}:{{{{ sip_port }}}});" in sock


# --- #181: the carrier LAN address (ADR-SBC-0022) ----------------------------
# The PBX tells carrier calls from phone calls by source address. The
# behaviour (no 477 after a restart, the refusal) is in check-service.sh.


def test_tcp_connections_take_a_random_source_port():
    text = TEMPLATE.read_text()
    assert re.search(r"^tcp_reuse_port=no$", text, re.MULTILINE)
    assert "trunk_port" not in text


def test_carrier_calls_leave_from_the_carrier_lan_address():
    text = TEMPLATE.read_text()
    assert "listen=udp:{{ carrier_ip }}:{{ sip_port }}\nlisten=tcp:{{ carrier_ip }}:{{ sip_port }}\n" in text
    # The carrier socket is forced in route[PBX_SOCKET] only.
    assert text.count("force_send_socket(udp:{{ carrier_ip }}:{{ sip_port }});") == 1
    wan = route("route[FROM_WAN]")
    tail = wan[wan.index("route(DLG_START);"):]
    assert '$du = "sip:{{ pbx_ip }}:{{ pbx_port }}";' in tail
    assert "$var(pbx_trunk) = 1;" in tail[tail.index("if ($var(trunk) > 0) {"):]


def test_every_lan_side_check_includes_the_carrier_lan_address():
    text = TEMPLATE.read_text()
    # Only the two Jinja variables spell out the LAN-side test by hand.
    assert text.count('$Ri == "SBC_INT_IP"') == 2 and text.count('$Ri != "SBC_INT_IP"') == 2
    assert text.count("{{ on_lan }}") == 2
    assert text.count("{{ off_lan }}") == 4


def test_phone_calls_from_the_pbx_on_the_carrier_lan_address_are_refused():
    body = route("route[FROM_PBX]")
    phone = body[body.index('if ($(ru{uri.param,alias}) != "") {'):]
    refusal = phone[:phone.index("route(TO_PHONE);")]
    assert 'if ($Ri == "{{ carrier_ip }}") {' in refusal
    assert 'sl_send_reply("403", "Not a carrier destination");' in refusal
    assert "xlog(" in refusal
    # Initial requests only: route[WITHINDLG] does not check the socket.
    assert "carrier_ip" not in withindlg()


def test_pbx_options_to_the_sbc_are_answered_before_any_forwarding():
    # #187, RES-SBC-0014: the PBX's qualify of its trunk is answered at the
    # SBC. A phone's Contact (alias) is myself too and must go on to the
    # phone, so the check excludes it; it comes before Record-Route and
    # before any route to a phone or a trunk.
    body = route("route[FROM_PBX]")
    check = 'if (is_method("OPTIONS") && $(ru{uri.param,alias}) == "" && uri == myself) {'
    assert body.count(check) == 1
    start = body.index(check)
    answer = body[start:body.index("\n    }", start)]
    assert 'sl_send_reply("200", "OK");' in answer and "exit;" in answer
    assert start < body.index("record_route();")
    assert start < body.index("route(TO_PHONE);") < body.index("route(TO_TRUNK);")


def test_trunks_without_a_carrier_lan_address_refuse_every_carrier_call():
    wan = route("route[FROM_WAN]")
    refuse = wan[wan.index("{% if trunks_off %}"):wan.index("route(DLG_START);")]
    assert 'sl_send_reply("503", "Service Unavailable");' in refuse
    to_trunk = route("route[TO_TRUNK]")
    assert to_trunk.index("{% elif trunks_off %}") < to_trunk.index('sl_send_reply("503", "No carrier LAN address set");')


def test_every_request_to_the_pbx_goes_through_pbx_socket():
    wan = route("route[FROM_WAN]")
    register = wan[wan.index('if (is_method("REGISTER")) {'):wan.index("record_route();")]
    assert register.index("route(PBX_SOCKET);") < register.index("route(RELAY);")
    initial = wan[wan.index("record_route();"):]
    assert initial.count("$var(pbx_trunk) = 1;") == 1
    assert initial.index("route(PBX_SOCKET);") < initial.index("route(RELAY);")
    # In-dialog requests from the WAN, after the check that they go to the PBX.
    check = wan_check()
    assert check.index('sl_send_reply("403", "Forbidden");') < check.index("route(PBX_SOCKET);")


# --- #106: per-source call limit (DES-SBC-0004 section 11) ------------------
# The behaviour is S-4 in check-service.sh (CI); these check the wiring.


def test_source_limit_is_checked_for_phones_before_the_dialog_starts():
    body = route("route[FROM_WAN]")
    phone = body[body.index('$var(sbc_dir) = "phone-in";'):body.index("route(DLG_START);")]
    # Only a phone's initial INVITE: trunks take the other branch.
    assert 'if (is_method("INVITE")) {\n            route(SOURCE_LIMIT);' in phone
    after = body[body.index("route(DLG_START);"):]
    assert ('if ($var(trunk) == 0 && is_method("INVITE")) {\n'
            '        set_dlg_profile("phone_src", "$si");') in after
    # Counted before the call gets relay ports or reaches the PBX.
    assert after.index('set_dlg_profile("phone_src"') < after.index("route(MEDIA);")


def test_source_limit_refuses_with_503_and_alerts_but_never_bans():
    body = route("route[SOURCE_LIMIT]")
    assert body.index('get_profile_size("phone_src", "$si", "$var(src_calls)");') < body.index("route(ALERT);")
    assert "if ($var(src_calls) < {{ source_limit }}) {\n        return;" in body
    assert '$var(key) = "ref:sources:" + ($Ts / 300);' in body
    assert '$var(alert_kind) = "limit-source";' in body and "$var(alert_key) = $si;" in body
    assert body.rstrip().endswith('sl_send_reply("503", "Call limit reached");\n    exit;')
    assert "ipban" not in body and "BAN_BURST" not in body


def test_source_limit_setting_is_validated():
    text = TEMPLATE.read_text()
    assert ("{% set source_limit = source_limit if source_limit is regex_match(re_digits) "
            "and 1 <= source_limit|int <= 1000 else '10' %}") in text
    assert 'modparam("dialog", "profiles_with_value", "trunk_out;phone_src")' in text


# --- #172: a request Kamailio could not send ---------------------------------
# t_relay() returns the error at once (a 477), failure_route does not run,
# so route[RELAY] frees a new call's relay session itself. The behaviour is
# in check-service.sh (a TCP trunk call right after a restart).


def test_a_new_call_that_could_not_be_sent_frees_its_relay_session():
    relay = route("route[RELAY]")
    failed = relay[relay.index("if (!t_relay()) {"):relay.index("sl_reply_error();")]
    assert 'if (is_method("INVITE") && !has_totag()) {' in failed
    assert failed.index("route(RELAY_PICK);") < failed.index("rtpproxy_destroy();")
