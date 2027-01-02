#!/bin/sh
#
# Template tests T-CFG-1, T-CFG-6 and T-SVC-1 (TST-SBC-0001), run on FreeBSD after
# build-plugin.sh, which leaves opnsense/core in work/core and Kamailio
# installed (it is a package dependency).
#
# For each fixture config: render the OPNsense/SBC templates with OPNsense's
# own engine and check the result; for the enabled and hostile fixtures, also
# run `kamailio -c` on the rendered configuration. The hostile-* fixtures put
# the marker PWNED in every field (NFR-SBC-0007): it must not reach any
# generated file, and sourcing their sbc.conf must not run anything.

set -eu

SRC="$(pwd)"
CORE="${SRC}/work/core"
TEMPLATES="${SRC}/src/opnsense/service/templates"
OUT="${SRC}/work/render"
# FreeBSD builds Python libraries for its default Python only, so use
# whichever installed Python can import Jinja2.
PY=""
for CANDIDATE in python3.13 python3.12 python3.11 python3; do
    if command -v "${CANDIDATE}" > /dev/null && "${CANDIDATE}" -c 'import jinja2' 2>/dev/null; then
        PY="$(command -v "${CANDIDATE}")"
        break
    fi
done
[ -n "${PY}" ] || { echo "FAILED: no Python with Jinja2"; exit 1; }
echo "template engine runs on $("${PY}" -V)"

fail() { echo "FAILED: $*"; exit 1; }

rm -rf "${OUT}"
for FIXTURE in "${SRC}"/tests/fixtures/config/*.xml; do
    NAME="$(basename "${FIXTURE}" .xml)"
    echo ">>> Rendering with fixture ${NAME}"
    "${PY}" "${SRC}/tests/render_templates.py" --core "${CORE}" --templates "${TEMPLATES}" \
        --config "${FIXTURE}" --out "${OUT}/${NAME}"
    echo "--- sbc.conf"
    cat "${OUT}/${NAME}/usr/local/etc/sbc/sbc.conf"
done

echo ">>> Checking rendered values"
E="${OUT}/enabled/usr/local/etc/sbc/sbc.conf"
# Values are shell-quoted (shlex_quote), which leaves plain words unquoted.
for EXPECT in 'SBC_ENABLED=1' 'SBC_EXT_IF=vtnet0' 'SBC_INT_IF=vtnet1' \
    'SBC_SIP_PORT=5070' 'SBC_RTP_MIN=30000' 'SBC_RTP_MAX=31000' \
    'SBC_EXT_ADV=203.0.113.10'; do
    grep -qxF "${EXPECT}" "${E}" || fail "enabled sbc.conf lacks ${EXPECT}"
done
grep -qxF 'SBC_ENABLED=0' "${OUT}/disabled/usr/local/etc/sbc/sbc.conf" ||
    fail "disabled sbc.conf is not SBC_ENABLED=0"
K="${OUT}/enabled/usr/local/etc/kamailio/kamailio.cfg"
grep -q '^listen=udp:SBC_EXT_IP:5070 advertise SBC_EXT_ADV:5070 name "sbc_wan_udp"$' "${K}" || fail "kamailio.cfg external listener"
grep -q '^alias=SBC_EXT_ADV:5070$' "${K}" || fail "kamailio.cfg alias for the advertised address"
grep -q '^listen=udp:SBC_INT_IP:5070$' "${K}" || fail "kamailio.cfg internal listener"
grep -q '^listen=tcp:SBC_EXT_IP:5070 advertise SBC_EXT_ADV:5070 name "sbc_wan_tcp"$' "${K}" || fail "kamailio.cfg external TCP listener"
grep -q '^listen=tcp:SBC_INT_IP:5070$' "${K}" || fail "kamailio.cfg internal TCP listener"
# The carrier LAN address (ADR-SBC-0022): listeners on it, carrier calls
# sent from it over UDP and TCP, and no fixed TCP source port (#172).
grep -qxF 'SBC_CARRIER_IP=127.0.0.4' "${E}" || fail "enabled sbc.conf lacks the carrier LAN address"
grep -qxF 'SBC_TRUNKS=1' "${E}" || fail "enabled sbc.conf does not say trunks are enabled"
grep -q '^listen=udp:127.0.0.4:5070$' "${K}" || fail "kamailio.cfg carrier LAN address listener"
grep -q '^listen=tcp:127.0.0.4:5070$' "${K}" || fail "kamailio.cfg carrier LAN address TCP listener"
grep -q 'force_send_socket(udp:127.0.0.4:5070);' "${K}" || fail "kamailio.cfg carrier calls not sent from the carrier LAN address"
grep -q 'force_send_socket(tcp:127.0.0.4:5070);' "${K}" || fail "kamailio.cfg TCP carrier calls not sent from the carrier LAN address"
grep -q '^udp_mtu=1300$' "${K}" || fail "kamailio.cfg udp_mtu (#152)"
grep -q '^tcp_reuse_port=no$' "${K}" || fail "kamailio.cfg tcp_reuse_port must be off (#172)"
if grep -qE 'SBC_INT_IP:5080|:5080\)' "${K}"; then
    fail "kamailio.cfg still uses the old trunk port"
fi
# No carrier LAN address with trunks enabled: phones still work, carrier
# calls are refused, and the PBX trunk listeners are gone (ADR point 7).
NC="${OUT}/no-carrier/usr/local/etc/kamailio/kamailio.cfg"
grep -qxF "SBC_CARRIER_IP=''" "${OUT}/no-carrier/usr/local/etc/sbc/sbc.conf" || fail "no-carrier sbc.conf has a carrier address"
grep -qxF 'SBC_TRUNKS=1' "${OUT}/no-carrier/usr/local/etc/sbc/sbc.conf" || fail "no-carrier sbc.conf does not say trunks are enabled"
grep -qF 'sl_send_reply("503", "No carrier LAN address set");' "${NC}" || fail "no-carrier kamailio.cfg sends calls to carriers"
grep -qF 'no carrier LAN address is set' "${NC}" || fail "no-carrier kamailio.cfg does not refuse carrier calls"
grep -qF 'is_in_subnet("$si", "198.51.100.5/32")' "${NC}" || fail "no-carrier kamailio.cfg forgets the trunk's networks"
if grep -qE '^listen=(udp|tcp):127\.0\.0\.4' "${NC}"; then
    fail "no-carrier kamailio.cfg listens on a carrier LAN address"
fi
grep -q 'is_in_subnet("$si", "198.51.100.5/32")' "${K}" || fail "kamailio.cfg trunk A source match"
if grep -q '198.51.100.0/24\|sip.example.net' "${K}"; then
    fail "kamailio.cfg includes the disabled trunk B"
fi
# FR-SBC-TRK-0003 (RES-SBC-0004): trunk SDP addresses are used as given, in
# requests and replies, and nothing turns on symmetric latching ("w"), which
# let an early attacker take a call's audio in the lab.
grep -q 'rtpproxy_manage("eir");' "${K}" || fail "kamailio.cfg does not trust trunk SDP addresses"
[ "$(grep -c 'route(WAN_MEDIA);' "${K}")" -eq 2 ] || fail "kamailio.cfg WAN requests and replies do not both use WAN_MEDIA"
if grep -qE 'rtpproxy_manage\("[^"]*w' "${K}"; then
    fail "kamailio.cfg uses symmetric latching (w)"
fi
# Carrier media relay (#107, ADR-SBC-0020): off without media networks, so
# the enabled fixture renders as before.
grep -qxF 'SBC_CARRIER_RELAY=0' "${E}" || fail "enabled sbc.conf turns on the carrier media relay"
# HA (#108, ADR-SBC-0023): no chosen addresses and no CARP check on a single
# firewall; on the pair, the chosen VIPs and only the SBC's CARP VIPs.
for EXPECT in "SBC_EXT_VIP=''" "SBC_INT_VIP=''" "SBC_CARP=''"; do
    grep -qxF "${EXPECT}" "${E}" || fail "enabled sbc.conf lacks ${EXPECT}"
done
HA="${OUT}/ha/usr/local/etc/sbc/sbc.conf"
for EXPECT in 'SBC_EXT_VIP=198.51.100.1' 'SBC_INT_VIP=127.0.0.3' "SBC_CARP='1@vtnet0 2@vtnet1 3@vtnet1'"; do
    grep -qxF "${EXPECT}" "${HA}" || fail "ha sbc.conf lacks ${EXPECT}"
done
if grep -qF '7723' "${K}" || grep -qF 'set_rtp_proxy_set(' "${K}"; then
    fail "kamailio.cfg uses the carrier media relay without media networks"
fi
MN="${OUT}/media-networks/usr/local/etc/kamailio/kamailio.cfg"
for EXPECT in 'SBC_CARRIER_RELAY=1' 'SBC_CARRIER_RTP_MIN=32000' 'SBC_CARRIER_RTP_MAX=32999'; do
    grep -qxF "${EXPECT}" "${OUT}/media-networks/usr/local/etc/sbc/sbc.conf" || fail "media-networks sbc.conf lacks ${EXPECT}"
done
grep -qF 'modparam("rtpproxy", "rtpproxy_sock", "1 == udp:127.0.0.1:7723")' "${MN}" || fail "kamailio.cfg has no carrier media relay set"
grep -qF '$var(trunk_media) = 1;' "${MN}" || fail "kamailio.cfg trunk A is not on the carrier media relay"
"${PY}" - "${MN}" <<'CARRIER' || fail "kamailio.cfg symmetric latching outside the carrier media relay"
import re, sys
cfg = open(sys.argv[1]).read()
# "w" appears once: in WAN_MEDIA, inside the carrier relay's branch.
assert re.findall(r'rtpproxy_manage\("[^"]*w[^"]*"\)', cfg) == ['rtpproxy_manage("eirw")'], "w elsewhere"
wan = cfg[cfg.index('route[WAN_MEDIA] {'):]
wan = wan[:wan.index('\n}\n')]
branch = wan[wan.index('if ($avp(sbc_relay) == 1) {'):]
assert branch.index('rtpproxy_manage("eirw");') < branch.index('}'), branch
# Every place that talks to rtpproxy for a call picks the relay first.
for route in ('route[MEDIA] {', 'onreply_route[MANAGE_REPLY] {', 'failure_route[MANAGE_FAILURE] {'):
    body = cfg[cfg.index(route):]
    body = body[:body.index('\n}\n')]
    assert 'route(RELAY_PICK);' in body, route
    first = body.index('rtpproxy_')
    assert 'route(RELAY_PICK);' in body[:first] or 'set_rtp_proxy_set(' in body[:first], route
# A CANCEL has no relay of its own: it deletes on both.
media = cfg[cfg.index('route[MEDIA] {'):]
cancel = media[media.index('if (is_method("CANCEL")) {'):]
cancel = cancel[:cancel.index('return;')]
assert 'set_rtp_proxy_set("0");' in cancel and 'set_rtp_proxy_set("1");' in cancel, cancel
CARRIER
# SIP over TLS (#105, ADR-SBC-0021): off in the enabled fixture, which loads
# no tls module and has no TLS listener, but still refuses SRTP-only offers
# (D-10) and sips: over plain transports (RFC 5630).
grep -qxF 'SBC_TLS=0' "${E}" || fail "enabled sbc.conf turns on TLS"
if grep -qF 'loadmodule "tls.so"' "${K}" || grep -q '^listen=tls:' "${K}"; then
    fail "kamailio.cfg uses TLS while it is off"
fi
grep -qF 'sl_send_reply("488", "SRTP not supported");' "${K}" || fail "kamailio.cfg does not refuse SRTP-only offers"
grep -qF 'sl_send_reply("416", "sips: needs TLS");' "${K}" || fail "kamailio.cfg does not refuse sips: over plain transports"
grep -qxF 'tcp_connection_lifetime=3605' "${K}" || fail "kamailio.cfg tcp_connection_lifetime"
TC="${OUT}/tls/usr/local/etc/sbc/sbc.conf"
TK="${OUT}/tls/usr/local/etc/kamailio/kamailio.cfg"
for EXPECT in 'SBC_TLS=1' 'SBC_TLS_CERT=sbccert' 'SBC_TLS_PORT=5071'; do
    grep -qxF "${EXPECT}" "${TC}" || fail "tls sbc.conf lacks ${EXPECT}"
done
grep -qxF 'listen=tls:SBC_EXT_IP:5071 advertise SBC_EXT_ADV:5071' "${TK}" || fail "kamailio.cfg external TLS listener"
grep -qxF 'enable_tls=yes' "${TK}" && grep -qxF 'tls_threads_mode=2' "${TK}" || fail "kamailio.cfg TLS core settings"
grep -qxF 'modparam("tls", "config", "/usr/local/etc/kamailio/tls/tls.cfg")' "${TK}" || fail "kamailio.cfg tls.cfg path"
if grep -q '^listen=tls:SBC_INT_IP' "${TK}"; then
    fail "kamailio.cfg listens for TLS on the internal interface"
fi
grep -qF '$du = "sip:198.51.100.6:5060;transport=tcp";' "${TK}" || fail "kamailio.cfg TCP trunk B"
grep -qF '$xavp(tls=>server_name) = "sip.tls.example.net";' "${TK}" &&
    grep -qF '$xavp(tls[0]=>server_id) = "33333333-4444-5555-6666-777777777777";' "${TK}" ||
    fail "kamailio.cfg TLS trunk C profile"
grep -qF '$du = "sip:198.51.100.8:5062;transport=tls";' "${TK}" || fail "kamailio.cfg TLS trunk D"
grep -qF 'force_send_socket(tls:SBC_EXT_IP:5071);' "${TK}" || fail "kamailio.cfg TLS trunk socket"
"${PY}" - "${TK}" <<'TLS' || fail "kamailio.cfg TLS trunks without a guard"
import sys
cfg = open(sys.argv[1]).read()
# Every TLS branch sits under #!ifdef SBC_TLS, with a 503 when TLS is off,
# and trunk C (check on) also needs the name check.
assert cfg.count('sl_send_reply("503", "TLS unavailable");') == 2, "TLS off"
c = cfg[cfg.index('if ($var(host) == "sip.tls.example.net") {'):]
assert c.index('#!ifndef SBC_TLS_NAMECHECK') < c.index('$du = "sip:sip.tls.example.net:5061;transport=tls";'), c[:600]
du = cfg.index('$du = "sip:198.51.100.8:5062;transport=tls";')
d = cfg[cfg.rindex('if ($var(host) == "198.51.100.8") {', 0, du):du]
assert 'SBC_TLS_NAMECHECK' not in d, "check off still needs the name check"
TLS
grep -qxF 'SBC_CARRIER_RELAY=1' "${OUT}/hostile-trunks/usr/local/etc/sbc/sbc.conf" ||
    fail "the valid media network of Carrier C was dropped"
# FR-SBC-SEC-0006 (DES-SBC-0001 4.1.1): the fixture allows 3 failures in 5
# minutes and bans for 30.
grep -qF 'modparam("htable", "htable", "authfail=>size=8;autoexpire=300;updateexpire=0;")' "${K}" ||
    fail "kamailio.cfg authfail table"
grep -qF 'modparam("htable", "htable", "ipban=>size=8;autoexpire=1800;")' "${K}" || fail "kamailio.cfg ipban table"
grep -qF 'if ($var(fails) >= 3) {' "${K}" || fail "kamailio.cfg ban threshold"
grep -qF 'if (($Ri != "SBC_INT_IP" && $Ri != "127.0.0.4") && $sht(ipban=>$si) != $null) {' "${K}" || fail "kamailio.cfg ban check (both LAN-side addresses exempt)"
# Live view (DES-SBC-0003): JSON-RPC on a FIFO only, dialogs labelled with the
# trunk's model UUID, challenged INVITEs counted, bans holding their start.
grep -qF 'modparam("jsonrpcs", "transport", 2)' "${K}" || fail "kamailio.cfg jsonrpcs is not FIFO only"
grep -qF 'modparam("jsonrpcs", "fifo_name", "/var/run/kamailio/kamailio_rpc.fifo")' "${K}" || fail "kamailio.cfg jsonrpcs FIFO"
grep -qF 'modparam("jsonrpcs", "fifo_mode", 0600)' "${K}" || fail "kamailio.cfg jsonrpcs FIFO mode"
[ "$(grep -c 'route(DLG_START);' "${K}")" -eq 3 ] || fail "kamailio.cfg does not label calls from the WAN, to phones and to trunks"
grep -qF '$var(trunk_uuid) = "11111111-2222-3333-4444-555555555555";' "${K}" || fail "kamailio.cfg trunk A UUID"
grep -qF 'update_stat("sbc:challenged_invites", "+1");' "${K}" || fail "kamailio.cfg challenged INVITE counter"
grep -qF '$sht(ipban=>$si) = $Ts;' "${K}" || fail "kamailio.cfg bans do not store their start time"
# Flood bans, scanner drop and the remote-phone allow-list (#103, DES-SBC-0001
# 4.1.2 to 4.1.4): 20 requests a second in 2-second units, the default
# scanner list lowercased with dots escaped, the fixture's two networks, all
# screened before max-forwards and never for trunks.
grep -qF 'loadmodule "pike.so"' "${K}" || fail "kamailio.cfg does not load pike"
grep -qF 'modparam("pike", "sampling_time_unit", 2)' "${K}" || fail "kamailio.cfg pike sampling unit"
grep -qF 'modparam("pike", "reqs_density_per_unit", 40)' "${K}" || fail "kamailio.cfg flood limit"
grep -qF 'modparam("htable", "htable", "dropped=>size=8;autoexpire=600;updateexpire=0;")' "${K}" || fail "kamailio.cfg drop-log table"
grep -qF '$(ua{s.tolower}) =~ "friendly-scanner|sipvicious|sipcli|sip-scan|iwar|sundayddr|vaxsipuseragent|sivus|pplsip")' "${K}" ||
    fail "kamailio.cfg scanner User-Agent match"
grep -qF 'is_in_subnet("$si", "127.0.0.0/8")' "${K}" && grep -qF 'is_in_subnet("$si", "198.51.100.64/27")' "${K}" ||
    fail "kamailio.cfg remote-phone allow-list"
grep -qF '$var(drop_kind) = "unlisted";' "${K}" || fail "kamailio.cfg does not drop sources outside the allow-list"
grep -qF 'after a flood of more than 20 requests a second' "${K}" || fail "kamailio.cfg flood ban"
[ "$(grep -c 'route(BAN_BURST);' "${K}")" -eq 2 ] || fail "kamailio.cfg flood and authentication bans do not both count towards ban-burst"
"${PY}" - "${K}" <<'ORDER' || fail "kamailio.cfg screening order"
import sys
cfg = open(sys.argv[1]).read()
start = cfg.index('route[WAN_SCREEN] {')
body = cfg[start:cfg.index('\n}\n', start)]
# Trunks first, then scanners, then the flood check, then the allow-list.
order = ['route(TRUNK_SOURCE);', '$(ua{s.tolower})', 'pike_check_req()', '$var(drop_kind) = "unlisted";']
assert [body.index(x) for x in order] == sorted(body.index(x) for x in order), body
reqinit = cfg[cfg.index('route[REQINIT] {'):]
assert reqinit.index('route(WAN_SCREEN);') < reqinit.index('mf_process_maxfwd_header')
ORDER

# Toll fraud (DES-SBC-0004; T-FRAUD-2): the fixture's trunk A has small
# limits and prefix lists, and every rendered policy file must parse
# (Kamailio never reports a bad line, RES-SBC-0007 F-3, F-6).
grep -qF 'modparam("mtree", "mtree", "name=trunks;dbtable=trunks;type=0")' "${K}" || fail "kamailio.cfg trunks policy tree"
grep -qF 'modparam("mtree", "db_url", "text:///usr/local/etc/kamailio/sbc-policy")' "${K}" || fail "kamailio.cfg policy directory"
grep -qF '$var(limit_conc) = 2;' "${K}" || fail "kamailio.cfg concurrent limit"
# Per-source call limit (#106): the fixture's 2, checked before the dialog starts.
grep -qF 'if ($var(src_calls) < 2) {' "${K}" || fail "kamailio.cfg per-source call limit"
grep -qF 'modparam("dialog", "profiles_with_value", "trunk_out;phone_src")' "${K}" || fail "kamailio.cfg trunk_out and phone_src profiles"
grep -qF '$var(limit_hour) = 8;' "${K}" || fail "kamailio.cfg hourly limit"
grep -qF '$var(warn_conc) = 1;' "${K}" || fail "kamailio.cfg concurrent warning level"
grep -qF '$var(warn_hour) = 4;' "${K}" || fail "kamailio.cfg hourly warning level"
# Kill switch (#102, DES-SBC-0004 section 6): off unless set, checked after
# the emergency numbers.
grep -qF 'modparam("htable", "htable", "sbcctl=>size=2;")' "${K}" || fail "kamailio.cfg kill-switch table"
grep -qF '    $sht(sbcctl=>outbound_block) = 0;' "${K}" || fail "kamailio.cfg kill switch does not start off"
grep -qF 'if ($sht(sbcctl=>outbound_block) == 1) {' "${K}" || fail "kamailio.cfg kill-switch check"
"${PY}" - "${K}" <<'ORDER' || fail "kamailio.cfg checks the kill switch before the emergency numbers"
import sys
cfg = open(sys.argv[1]).read()
assert cfg.index('$var(emergency) = 1;') < cfg.index('if ($sht(sbcctl=>outbound_block) == 1) {')
# Business hours come after the kill switch (DES-SBC-0004 section 9).
assert cfg.index('if ($sht(sbcctl=>outbound_block) == 1) {') < cfg.index('!tmrec_match("$var(hours_rule)")')
ORDER
# Business hours (T-FRAUD-5; #102, RES-SBC-0008): trunk A's window renders
# to the minute, off as the fixture says.
grep -qF 'loadmodule "tmrec.so"' "${K}" || fail "kamailio.cfg does not load tmrec"
grep -qF '$var(hours_rule) = "20200106T083000|PT8H45M|weekly|||MO,WE";' "${K}" || fail "kamailio.cfg business-hours rule"
grep -qF '$var(hours_action) = 0;' "${K}" || fail "kamailio.cfg business hours not off"
# Emergency numbers (#150): under NANP, 1 and +1 in front match too, and
# every call alerts unless the alert is off.
grep -qF 'if ($var(num) == "933" || $var(num) == "1933" || $var(num) == "+1933") {' "${K}" ||
    fail "kamailio.cfg emergency number 933 and its 1 and +1 forms"
grep -qF 'route(EMERGENCY_ALERT);' "${K}" || fail "kamailio.cfg emergency-call alert not on by default"
EO="${OUT}/emergency-other/usr/local/etc/kamailio/kamailio.cfg"
grep -qF 'if ($var(num) == "112") {' "${EO}" || fail "the other plan does not match 112 exactly"
if grep -qF '"+1112"' "${EO}"; then
    fail "the other plan renders the NANP 1 and +1 forms"
fi
if grep -qF 'route(EMERGENCY_ALERT);' "${EO}"; then
    fail "the emergency-call alert is rendered while it is off"
fi
grep -qF 'if ($var(n) >= 6) {' "${K}" || fail "kamailio.cfg auth-burst threshold"
grep -qF 'if ($var(bans) >= 2) {' "${K}" || fail "kamailio.cfg ban-burst threshold"
P="${OUT}/enabled/usr/local/etc/kamailio/sbc-policy"
for EXPECT in '1:001+4420:deny' '2:001+12125550199:deny' '3:001+44:allow' '4:001+1268555:allow'; do
    grep -qxF "${EXPECT}" "${P}/trunks" || fail "trunks policy lacks ${EXPECT}"
done
grep -qxF '1:+1:domestic' "${P}/plan" || fail "NANP plan tree"
grep -qE '^[0-9]+:\+1876:international$' "${P}/plan" || fail "NANP plan lacks the Caribbean"
for FIXTURE in "${OUT}"/*/usr/local/etc/kamailio/sbc-policy; do
    "${PY}" "${SRC}/tests/check_policy.py" "${FIXTURE}" --trunks 1 || fail "policy files in ${FIXTURE}"
done

echo ">>> Hostile input (T-CFG-6)"
# Case-insensitive: scanner strings are lowercased when rendered (#103).
if grep -rni PWNED "${OUT}"/hostile-*; then
    fail "a hostile value reached a generated file"
fi
rm -f /tmp/os-sbc-PWNED
for C in "${OUT}"/hostile-*/usr/local/etc/sbc/sbc.conf; do
    sh -n "${C}" || fail "${C} is not valid sh"
    # shellcheck source=/dev/null
    ( set -eu; . "${C}"; [ "${SBC_ENABLED}" = 1 ] ) || fail "${C} does not source cleanly"
done
[ ! -e /tmp/os-sbc-PWNED ] || fail "sourcing a hostile sbc.conf ran a command"
G="${OUT}/hostile-general/usr/local/etc/sbc/sbc.conf"
for EXPECT in "SBC_EXT_IF=''" "SBC_INT_IF=''" "SBC_EXT_ADV=''" "SBC_CARRIER_IP=''" 'SBC_SIP_PORT=5060' \
    "SBC_EXT_VIP=''" 'SBC_INT_VIP=127.0.0.3' "SBC_CARP=''" \
    'SBC_RTP_MIN=10000' 'SBC_RTP_MAX=20000'; do
    grep -qxF "${EXPECT}" "${G}" || fail "hostile-general sbc.conf lacks ${EXPECT}"
done
HG="${OUT}/hostile-general/usr/local/etc/kamailio/kamailio.cfg"
grep -q 'no PBX address is configured' "${HG}" || fail "an invalid PBX address did not give the no-PBX config"
grep -q '^listen=udp:SBC_EXT_IP:5060 ' "${HG}" || fail "an invalid SIP port did not fall back to 5060"
grep -qF 'authfail=>size=8;autoexpire=600;updateexpire=0;' "${HG}" || fail "invalid ban settings did not fall back to the defaults"
grep -qF '    $sht(sbcctl=>outbound_block) = 0;' "${HG}" || fail "an invalid kill-switch value did not leave it off"
grep -qF 'modparam("pike", "reqs_density_per_unit", 40)' "${HG}" || fail "an invalid flood limit did not fall back to 20"
grep -qF '# source that is not a trunk (phone_src, at most 10 each; #106,' "${HG}" ||
    fail "an invalid per-source call limit did not fall back to 10"
SO="${OUT}/scanners-off/usr/local/etc/kamailio/kamailio.cfg"
grep -qF 'route(WAN_SCREEN);' "${SO}" || fail "scanners-off kamailio.cfg does not screen WAN requests"
if grep -qF '$(ua{s.tolower})' "${SO}"; then
    fail "Drop SIP scanners off still renders the User-Agent check"
fi
if grep -qF '$var(drop_kind) = "unlisted";' "${SO}"; then
    fail "an empty allow-list still drops phones"
fi
HT_P="${OUT}/hostile-trunks/usr/local/etc/kamailio/sbc-policy/trunks"
[ "$(grep -c . "${HT_P}")" -eq 3 ] || fail "hostile prefixes reached the trunks policy"
grep -qxF '1:001+53:deny' "${HT_P}" && grep -qxF '2:001+44:allow' "${HT_P}" || fail "valid prefixes of Carrier C were dropped"
HT="${OUT}/hostile-trunks/usr/local/etc/kamailio/kamailio.cfg"
grep -qF '$var(hours_action) = 2;' "${HT}" &&
    grep -qF '$var(hours_rule) = "20200106T080000|PT10H0M|weekly|||MO,TU,WE,TH,FR";' "${HT}" ||
    fail "hostile business hours did not fall back to the default window"
grep -qF '    $sht(sbcctl=>outbound_block) = 1;' "${HT}" || fail "the kill switch set on did not start Kamailio blocked"
grep -qF 'is_in_subnet("$si", "198.51.100.7/32")' "${HT}" || fail "the valid network of Carrier C was dropped"
grep -qF 'modparam("pike", "reqs_density_per_unit", 40)' "${HT}" || fail "a flood limit over 1000 did not fall back to 20"
grep -qF '$(ua{s.tolower}) =~ "friendly-scanner|iwar")' "${HT}" || fail "hostile scanner strings were not left out"
grep -qF 'is_in_subnet("$si", "203.0.113.0/24")' "${HT}" || fail "the valid allow-list network was dropped"
if grep -qF '10.9.9.0/24' "${HT}"; then
    fail "kamailio.cfg includes a hostile allow-list network"
fi
grep -qF 'if ($var(host) == "198.51.100.7") {' "${HT}" || fail "Carrier C was dropped"
grep -qF '$var(limit_conc) = 10;' "${HT}" && grep -qF '$var(limit_hour) = 60;' "${HT}" &&
    grep -qF '$var(allow_intl) = 0;' "${HT}" || fail "invalid trunk limits did not fall back to the defaults"
if grep -qE 'trunk_uuid\) = "[^"]' "${HT}"; then
    fail "kamailio.cfg uses a trunk UUID that is not a UUID"
fi
if grep -qF '10.0.0.0/8' "${HT}" || grep -qF '198.51.100.0/24' "${HT}" || grep -qF '198.51.100.5' "${HT}"; then
    fail "kamailio.cfg includes a trunk or network with a hostile value"
fi

echo ">>> Trunk health (T-TRK-1, #188, ADR-SBC-0024)"
# The list holds enabled UDP and TCP trunks with Probe on, and kamailio.cfg
# loads dispatcher only when it holds one. TLS trunks are never probed.
HL="${OUT}/health/usr/local/etc/kamailio/kamailio.cfg"
dslist() { cat "${OUT}/$1/usr/local/etc/kamailio/dispatcher.list"; }
[ "$(dslist health)" = "1 sip:198.51.100.5:5060 0 0 duid=11111111-2222-3333-4444-555555555555;sockname=sbc_wan_udp
1 sip:198.51.100.5:5062;transport=tcp 0 0 duid=22222222-3333-4444-5555-666666666666;sockname=sbc_wan_tcp" ] ||
    fail "health dispatcher.list: $(dslist health)"
for EXPECT in 'loadmodule "dispatcher.so"' 'modparam("dispatcher", "ds_ping_interval", 5)' \
    'modparam("dispatcher", "ds_probing_threshold", 2)' 'modparam("dispatcher", "ds_inactive_threshold", 1)' \
    'modparam("dispatcher", "ds_ping_from", "sip:os-sbc@SBC_EXT_ADV")' 'if (!ds_is_active("1")) {'; do
    grep -qF "${EXPECT}" "${HL}" || fail "health kamailio.cfg lacks ${EXPECT}"
done
grep -qF 'No trunk is answering' "${HL}" && fail "health kamailio.cfg answers 503 although no answer was chosen"
# The enabled fixture keeps the defaults and no qualify gating.
[ "$(dslist enabled)" = "1 sip:198.51.100.5:5060 0 0 duid=11111111-2222-3333-4444-555555555555;sockname=sbc_wan_udp" ] ||
    fail "enabled dispatcher.list: $(dslist enabled)"
grep -qF 'modparam("dispatcher", "ds_ping_interval", 30)' "${K}" &&
    grep -qF 'modparam("dispatcher", "ds_probing_threshold", 3)' "${K}" || fail "enabled kamailio.cfg: trunk health defaults"
grep -qF 'ds_is_active' "${K}" && fail "enabled kamailio.cfg gates the PBX's qualify although it is off"
# tls: trunk B has Probe off, C and D are TLS, so only A is probed; the two
# TLS trunks say why at start, and a trunk that isn't probed keeps gating off.
[ "$(dslist tls)" = "1 sip:198.51.100.5:5060 0 0 duid=11111111-2222-3333-4444-555555555555;sockname=sbc_wan_udp" ] ||
    fail "tls dispatcher.list: $(dslist tls)"
[ "$(grep -c "is not probed: a ping can't use the trunk's TLS settings" "${TK}")" -eq 2 ] ||
    fail "tls kamailio.cfg: TLS trunks not named as not probed"
# No enabled trunk: an empty list and no dispatcher.
[ -z "$(dslist disabled | tr -d '[:space:]')" ] || fail "disabled dispatcher.list is not empty: $(dslist disabled)"
if grep -qF 'loadmodule "dispatcher.so"' "${OUT}/disabled/usr/local/etc/kamailio/kamailio.cfg"; then
    fail "disabled kamailio.cfg loads dispatcher with nothing to probe"
fi
# Hostile trunks: only the one valid trunk, its hostile UUID replaced.
[ "$(dslist hostile-trunks)" = "1 sip:198.51.100.7:5060 0 0 duid=trunk-001;sockname=sbc_wan_udp" ] ||
    fail "hostile-trunks dispatcher.list: $(dslist hostile-trunks)"

echo ">>> kamailio -c on the rendered configuration"
# Two local addresses stand in for the external and internal interfaces.
ifconfig lo0 alias 127.0.0.2/32 2>/dev/null || true
# The fixtures' carrier LAN address (ADR-SBC-0022).
ifconfig lo0 alias 127.0.0.4/32 2>/dev/null || true
mkdir -p /usr/local/etc/kamailio
cat > /usr/local/etc/kamailio/sbc-local.cfg <<LOCAL
#!substdef "!SBC_EXT_IP!127.0.0.1!g"
#!substdef "!SBC_INT_IP!127.0.0.2!g"
#!substdef "!SBC_EXT_ADV!203.0.113.10!g"
LOCAL
# The tls fixture is checked here with SBC_TLS undefined (no certificate);
# check-service.sh runs it with TLS on.
for CFG in "${K}" "${HG}" "${HT}" "${SO}" "${EO}" "${MN}" "${TK}" "${NC}" "${HL}"; do
    echo "--- kamailio -c ${CFG}"
    kamailio -c -f "${CFG}"
done
echo "template tests passed"
