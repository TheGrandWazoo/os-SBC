#!/bin/sh
#
# Service smoke test (I-SVC-1, I-SVC-2 in TST-SBC-0001), run on the FreeBSD
# build VM after check-templates.sh. Kamailio and rtpproxy are installed (they
# are package dependencies); our scripts are copied where the package puts them.
#
# Starts the SBC through sbc.sh on two loopback interfaces, with a root-owned
# /var/run/kamailio left in the way on purpose (found on the first real
# install, #23), sends real SIP requests, then stops it. Small responders
# (tests/sip_responder.py) stand in for the PBX and a carrier, so the routing
# from the enabled fixture is exercised for real (#55):
#   PBX 192.0.2.20:5060, trunk A 198.51.100.5:5060. The SBC's LAN address is
#   127.0.0.3 and its carrier LAN address 127.0.0.4 (ADR-SBC-0022): the
#   stand-in PBX's reason phrases name the source address, which is how
#   these checks tell carrier calls from phone calls, as a real PBX does.

set -eu

SRC="$(pwd)"
SCRIPTS=/usr/local/opnsense/scripts/OPNsense/SBC
SBC="${SCRIPTS}/sbc.sh"
PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3)"

RESPONDER_PID=""
fail() {
    echo "FAILED: $*"
    tail -n 30 /var/log/messages 2>/dev/null || true
    [ -z "${RESPONDER_PID}" ] || { kill "${RESPONDER_PID}" 2>/dev/null || true; cat /tmp/sip_responder.log || true; }
    "${SBC}" stop || true
    exit 1
}
probe() { "${PY}" "${SRC}/tests/sip_probe.py" "$@"; }

echo ">>> Installing scripts and rendered configuration"
mkdir -p "${SCRIPTS}" /usr/local/etc/sbc /usr/local/etc/kamailio
cp "${SRC}"/src/opnsense/scripts/OPNsense/SBC/*.sh "${SRC}"/src/opnsense/scripts/OPNsense/SBC/*.py "${SCRIPTS}/"
chmod 755 "${SCRIPTS}"/*.sh "${SCRIPTS}"/*.py
# setup.sh runs restart.py by its shebang, as OPNsense has /usr/local/bin/python3.
[ -x /usr/local/bin/python3 ] || ln -s "${PY}" /usr/local/bin/python3
cp "${SRC}/work/render/enabled/usr/local/etc/kamailio/kamailio.cfg" /usr/local/etc/kamailio/kamailio.cfg
rm -rf /usr/local/etc/kamailio/sbc-policy
cp -R "${SRC}/work/render/enabled/usr/local/etc/kamailio/sbc-policy" /usr/local/etc/kamailio/sbc-policy
# As configd leaves them (found on the lab firewall): setup.sh must make
# them readable to Kamailio, or it does not start.
chown -R root:wheel /usr/local/etc/kamailio/sbc-policy
chmod 0750 /usr/local/etc/kamailio/sbc-policy
chmod 0640 /usr/local/etc/kamailio/sbc-policy/*
# The trunk-health list (#188), as configd leaves it too.
cp "${SRC}/work/render/enabled/usr/local/etc/kamailio/dispatcher.list" /usr/local/etc/kamailio/dispatcher.list
chown root:wheel /usr/local/etc/kamailio/dispatcher.list
chmod 0640 /usr/local/etc/kamailio/dispatcher.list
# Kamailio logs to local0; keep its lines in a file of their own, so the
# toll-fraud alerts can be checked (DES-SBC-0004 section 7).
ALERT_LOG=/var/log/sbc-ci.log
: > "${ALERT_LOG}"
grep -q "${ALERT_LOG}" /etc/syslog.conf || printf 'local0.*\t\t\t\t\t\t%s\n' "${ALERT_LOG}" >> /etc/syslog.conf
service syslogd restart || service syslogd onestart || echo "note: syslogd not restarted; alert lines are not checked"
ifconfig lo1 create 2>/dev/null || true
ifconfig lo1 inet 127.0.0.3/32 up
ifconfig lo1 alias 192.0.2.20/32
ifconfig lo1 alias 127.0.0.4/32
ifconfig lo0 alias 198.51.100.5/32
cat > /usr/local/etc/sbc/sbc.conf <<CONF
SBC_ENABLED="1"
SBC_EXT_IF="lo0"
SBC_INT_IF="lo1"
SBC_EXT_ADV="203.0.113.10"
SBC_CARRIER_IP="127.0.0.4"
SBC_TRUNKS="1"
SBC_SIP_PORT="5070"
SBC_RTP_MIN="30000"
SBC_RTP_MAX="31000"
CONF

echo ">>> Leaving a root-owned /var/run/kamailio in the way"
rm -rf /var/run/kamailio
mkdir -m 0755 /var/run/kamailio
ls -ld /var/run/kamailio

echo ">>> sbc.sh start"
"${SBC}" start || fail "sbc.sh start"
sleep 2
STATUS="$("${SBC}" status)"
echo "${STATUS}"
[ "${STATUS}" = "sbc is running" ] || fail "status after start: ${STATUS}"
sockstat -l | grep -E 'kamailio|rtpproxy' || true

echo ">>> Listeners only where configured"
sockstat -l -P udp | grep kamailio | grep -q '127.0.0.1:5070' || fail "no Kamailio listener on 127.0.0.1:5070"
sockstat -l -P udp | grep kamailio | grep -q '127.0.0.3:5070' || fail "no Kamailio listener on 127.0.0.3:5070"
sockstat -l -P udp | grep kamailio | grep -q '127.0.0.4:5070' || fail "no Kamailio listener on the carrier LAN address 127.0.0.4:5070"
if sockstat -l -P udp | grep kamailio | grep -qE '\*:5070|0\.0\.0\.0:5070'; then
    fail "Kamailio listens on all addresses"
fi
sockstat -l -P udp | grep rtpproxy | grep -q '127.0.0.1:7722' || fail "rtpproxy control socket not on 127.0.0.1:7722"

echo ">>> setup.sh runs once per start, not again from the rc hooks (#174)"
# Its last line names the interfaces; each run prints it once. Before the
# fix, the rtpproxy and kamailio rc hooks ran it again, and a TLS refusal
# was logged once per run.
STARTS_BEFORE="$(grep -c 'os-sbc: external ' "${ALERT_LOG}" 2>/dev/null || true)"
RESTART_OUT="$("${SBC}" restart 2>&1)" || fail "sbc.sh restart: ${RESTART_OUT}"
echo "${RESTART_OUT}"
[ "$(echo "${RESTART_OUT}" | grep -c '^os-sbc: external ')" -eq 1 ] ||
    fail "setup.sh ran more than once for one restart"
# The same line reaches the SBC log once per start: configd drops a
# script's output, so the log is where an admin sees it (#185, I-SVC-8).
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    STARTS_AFTER="$(grep -c 'os-sbc: external ' "${ALERT_LOG}" || true)"
    [ "$((STARTS_AFTER - ${STARTS_BEFORE:-0}))" -eq 1 ] ||
        fail "setup.sh's start line reached the SBC log $((STARTS_AFTER - ${STARTS_BEFORE:-0})) times for one restart"
fi
sleep 2
[ "$("${SBC}" status)" = "sbc is running" ] || fail "not running after the restart"
grep -qx 'kamailio_setup="/usr/local/opnsense/scripts/OPNsense/SBC/setup.sh"' /etc/rc.conf.d/kamailio ||
    fail "the boot-time setup hook is gone"

echo ">>> SIP: OPTIONS to the SBC answered"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --expect 200 || fail "OPTIONS"
probe --host 127.0.0.1 --uri-host 203.0.113.10 --port 5070 --method OPTIONS --expect 200 ||
    fail "OPTIONS to the advertised address not treated as local"

echo ">>> Stand-in PBX and carrier"
"${PY}" "${SRC}/tests/sip_responder.py" pbx=192.0.2.20:5060 \
    carrier=198.51.100.5:5060 > /tmp/sip_responder.log 2>&1 &
RESPONDER_PID=$!
sleep 1

echo ">>> Routing (I-TRK-1, I-TRK-3, I-SEC-4)"
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.5 --expect 486)" ||
    fail "trunk INVITE: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'Busy pbx from 127.0.0.4:' || fail "trunk INVITE not sent to the PBX from the carrier LAN address 127.0.0.4"
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --expect 486)" || fail "non-trunk INVITE: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'Busy pbx from 127.0.0.3:' || fail "non-trunk INVITE not sent to the PBX from the LAN address 127.0.0.3"

echo ">>> Requests to the PBX over 1300 bytes go over TCP (I-PBX-1, #152)"
# The unpadded INVITEs above arrived over UDP (their reason phrases have no
# "over TCP"). Padded, the phone's comes from the LAN address and the
# carrier's from the carrier LAN address, each from a random port
# (tcp_reuse_port off, ADR-SBC-0022), so the PBX can still tell them apart.
PAD="X-Pad: $(printf '%01300d' 0)"
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.5 --header "${PAD}" --expect 486)" ||
    fail "large trunk INVITE: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'Busy pbx over TCP from 127.0.0.4:' ||
    fail "large trunk INVITE not sent to the PBX over TCP from the carrier LAN address"
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --header "${PAD}" --expect 486)" ||
    fail "large non-trunk INVITE: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'Busy pbx over TCP from 127.0.0.3:' ||
    fail "large non-trunk INVITE not sent to the PBX over TCP from the LAN address"
OUT="$(probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 127.0.0.1:40002 --header "${PAD}" --expect 200 \
    --contact '<sip:1009@10.0.0.19:5070>;expires=60')" || fail "large REGISTER: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'OK pbx over TCP from 127.0.0.3:' || fail "large REGISTER not sent to the PBX over TCP from the LAN address"

echo ">>> ACK for a negative reply, with a preloaded Route, is absorbed (#122, I-SEC-11)"
# A phone with an outbound proxy set routes that ACK through the SBC with the
# original R-URI; the SBC must neither answer it nor keep retransmitting.
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --uri 'sip:*43@voip.example.com' \
    --expect 486 --ack-route '<sip:127.0.0.1:5070;lr>' --ack-wait 3)" ||
    fail "ACK with a preloaded Route: ${OUT}"
echo "${OUT}"
echo ">>> The PBX's qualify OPTIONS to the SBC are answered by the SBC (#187, I-PBX-4)"
# Forwarding them let a carrier that ignores OPTIONS block every outbound
# call (RES-SBC-0014). OPTIONS to a trunk's own address still go on.
for H in 127.0.0.3 127.0.0.4; do
    OUT="$(probe --host "${H}" --port 5070 --method OPTIONS --bind 192.0.2.20 --expect 200)" ||
        fail "PBX OPTIONS to the SBC at ${H}: ${OUT}"
    echo "${OUT}"
    if echo "${OUT}" | grep -q 'carrier from'; then
        fail "PBX OPTIONS to the SBC at ${H} went on to the trunk"
    fi
done
OUT="$(probe --host 127.0.0.4 --port 5070 --method OPTIONS --bind 192.0.2.20 \
    --uri 'sip:198.51.100.5:5060' --expect 200)" || fail "PBX OPTIONS to the trunk's address: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'carrier from' || fail "PBX OPTIONS to the trunk's own address not sent to the trunk"
probe --host 127.0.0.4 --port 5070 --method OPTIONS --expect none --timeout 2 ||
    fail "a request to the carrier LAN address not from the PBX was answered"
probe --host 127.0.0.3 --port 5070 --method OPTIONS --expect none --timeout 2 ||
    fail "a LAN request not from the PBX was answered"
probe --host 127.0.0.3 --port 5070 --method REGISTER --bind 192.0.2.20 --expect 403 || fail "REGISTER from the PBX"

echo ">>> Remote phone registration (I-REG-1, ADR-SBC-0008 option C)"
OUT="$(probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 127.0.0.1:40001 --expect 200 --show contact \
    --contact '<sip:1001@10.0.0.5:5070;line=x>;expires=60' \
    --contact '<sip:1001@10.0.0.6>;q=0.5, "Desk, 2" <sip:10.0.0.7:5080;ob>;reg-id=1')" || fail "REGISTER: ${OUT}"
echo "${OUT}"
for C in '<sip:1001@10.0.0.5:5070;line=x>;expires=60' '<sip:1001@10.0.0.6>;q=0.5' '<sip:10.0.0.7:5080;ob>;reg-id=1'; do
    echo "${OUT}" | grep -qF "Contact: ${C}" || fail "the phone did not get its Contact ${C} back"
done
grep -qF 'stored Contact: <sip:1001@127.0.0.3:5070;alias=127.0.0.1~40001~1;sbco=10.0.0.5~5070;line=x>;expires=60' /tmp/sip_responder.log ||
    fail "the PBX did not store the rewritten Contact"
probe --host 127.0.0.1 --port 5070 --method REGISTER --contact '*' --expect 200 || fail "REGISTER with Contact: *"
probe --host 127.0.0.1 --port 5070 --method REGISTER --contact '<sips:1001@10.0.0.5>' --expect 400 || fail "REGISTER with a sips: Contact"
OUT="$(probe --host 127.0.0.1 --port 5070 --method REGISTER --tcp --expect 200 --show contact \
    --contact '<sip:1001@10.0.0.9:5070;transport=tcp>')" || fail "REGISTER over TCP: ${OUT}"
echo "${OUT}" | grep -qF 'Contact: <sip:1001@10.0.0.9:5070;transport=tcp>' || fail "TCP phone did not get its Contact back"
grep -qE 'stored Contact: <sip:1001@127.0.0.3:5070;alias=127.0.0.1~[0-9]+~2;sbco=10.0.0.9~5070;sbct=tcp>' /tmp/sip_responder.log ||
    fail "TCP Contact not stored with alias proto 2 and sbct"

echo ">>> Contacts without parameters, or with transport only, rewrite without errors (#131)"
for C in '<sip:1003@10.0.0.11:5090>' '<sip:1004@10.0.0.12:5090;transport=udp>'; do
    OUT="$(probe --host 127.0.0.1 --port 5070 --method REGISTER --expect 200 --show contact --contact "${C}")" ||
        fail "REGISTER ${C}: ${OUT}"
    echo "${OUT}" | grep -qF "Contact: ${C}" || fail "the phone did not get its Contact ${C} back: ${OUT}"
done
grep -qE 'stored Contact: <sip:1003@127.0.0.3:5070;alias=127.0.0.1~[0-9]+~1;sbco=10.0.0.11~5090>$' /tmp/sip_responder.log ||
    fail "a Contact without parameters was not stored as it is"
grep -qE 'stored Contact: <sip:1004@127.0.0.3:5070;alias=127.0.0.1~[0-9]+~1;sbco=10.0.0.12~5090;sbct=udp>$' /tmp/sip_responder.log ||
    fail "a Contact with transport only was not stored with sbct alone"
if grep -h 'lval_assign' /var/log/messages "${ALERT_LOG}" 2>/dev/null; then
    fail "Kamailio logged a failed assignment while rewriting Contacts (#131)"
fi

echo ">>> PBX to a registered phone (I-REG-2 routing)"
"${PY}" "${SRC}/tests/sip_responder.py" phone=127.0.0.1:40001 > /tmp/sip_phone.log 2>&1 &
PHONE_PID=$!
sleep 1
U='sip:1001@127.0.0.3:5070;alias=127.0.0.1~40001~1;sbco=10.0.0.5~5070;line=x'
probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method OPTIONS --uri "${U}" --expect 200 || fail "PBX qualify of the phone"
probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri "${U}" --expect 486 || fail "PBX INVITE to the phone"
# A phone's call on the carrier LAN address is a misconfigured PBX
# (ADR-SBC-0022 point 5): refused, and never sent to the phone.
probe --host 127.0.0.4 --port 5070 --bind 192.0.2.20 --method INVITE --uri "${U}" --expect 403 ||
    fail "PBX INVITE to a phone on the carrier LAN address was not refused"
sleep 1
[ "$(grep -c '^phone got INVITE ' /tmp/sip_phone.log)" -eq 1 ] || fail "a phone call on the carrier LAN address reached the phone"
grep -q 'to a remote phone that the PBX sent to the carrier LAN address' "${ALERT_LOG}" ||
    echo "note: the carrier LAN address refusal line is not in ${ALERT_LOG}"
kill "${PHONE_PID}"
cat /tmp/sip_phone.log
grep -qF 'phone got INVITE sip:1001@10.0.0.5:5070;line=x SIP/2.0 from 127.0.0.1:5070' /tmp/sip_phone.log ||
    fail "the phone did not get its own Contact as the R-URI"

echo ">>> Authentication-failure bans (S-3, FR-SBC-SEC-0006, DES-SBC-0001 4.1.1)"
# The enabled fixture bans after 3 failures. The stand-in PBX answers any
# credentials with 401, username "stale" with stale=true, a REGISTER to user
# "challenge" with a first challenge and one to "forbidden" with 403.
AUTHZ='Authorization: Digest username="1001", realm="ci", nonce="n1", uri="sip:127.0.0.1", response="bad"'
STALE='Authorization: Digest username="stale", realm="ci", nonce="n0", uri="sip:127.0.0.1", response="old"'
kc() { kamcmd -s unix:/var/run/kamailio/kamailio_ctl "$@"; }
for A in 66 67 68 69 80 81; do
    ifconfig lo0 alias "198.51.100.${A}/32"
done
for I in 1 2 3 4; do
    probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.67 \
        --uri sip:challenge@127.0.0.1:5070 --expect 401 || fail "first challenge ${I} not answered"
    probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.67 \
        --header "${STALE}" --expect 401 || fail "stale nonce ${I} not answered"
    probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.5 \
        --header "${AUTHZ}" --expect 401 || fail "trunk source ${I} not answered; trunks are never banned"
done
for I in 1 2 3; do
    probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.66 \
        --header "${AUTHZ}" --expect 401 || fail "wrong password ${I}"
done
probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.66 --header "${AUTHZ}" \
    --expect none --timeout 2 || fail "a banned source's REGISTER was answered"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --bind 198.51.100.66 --expect none --timeout 2 ||
    fail "a banned source's OPTIONS was answered"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --expect 200 || fail "a ban affected another source"
for I in 1 2 3; do
    probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.68 \
        --header "${AUTHZ}" --expect 401 || fail "INVITE with a wrong password ${I}"
    probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.69 \
        --uri sip:forbidden@127.0.0.1:5070 --expect 403 || fail "REGISTER refused with 403 ${I}"
done
probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.68 --expect none --timeout 2 ||
    fail "INVITE failures did not ban"
probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.69 --expect none --timeout 2 ||
    fail "403s to REGISTER did not ban"
BANS="$(kc htable.dump ipban)"
echo "${BANS}"
echo "${BANS}" | grep -q '198\.51\.100\.66' || fail "kamcmd htable.dump ipban does not list the ban"
if echo "${BANS}" | grep -qE '198\.51\.100\.(5|67)([^0-9]|$)'; then
    fail "a trunk, a first challenge or a stale nonce led to a ban"
fi
echo ">>> Scanners, remote-phone allow-list and flood bans (S-2, I-SEC-1, S-1; #103, DES-SBC-0001 4.1.2 to 4.1.4)"
# The enabled fixture lists 127.0.0.0/8 and 198.51.100.64/27; the trunk
# (198.51.100.5) and 198.51.100.120 to .122 are outside the list.
flood() { "${PY}" "${SRC}/tests/sip_flood.py" --host 127.0.0.1 --port 5070 "$@"; }
for A in 70 120 121; do
    ifconfig lo0 alias "198.51.100.${A}/32"
done
probe --host 127.0.0.1 --port 5070 --method OPTIONS --header 'User-Agent: friendly-scanner' \
    --expect none --timeout 2 || fail "a scanner User-Agent was answered"
probe --host 127.0.0.1 --port 5070 --method REGISTER --header 'User-Agent: SIPVicious 0.3.4' \
    --expect none --timeout 2 || fail "a scanner User-Agent in other letter case was answered"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --header 'User-Agent: MicroSIP/3.21.3' \
    --expect 200 || fail "a phone's User-Agent was dropped, or the scanner check banned its source"
for M in OPTIONS REGISTER INVITE; do
    probe --host 127.0.0.1 --port 5070 --method "${M}" --bind 198.51.100.121 --expect none --timeout 2 ||
        fail "${M} from outside the allow-list was answered"
done
probe --host 127.0.0.1 --port 5070 --method REGISTER --bind 198.51.100.70 --expect 200 ||
    fail "a phone on the allow-list could not register"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --bind 198.51.100.5 --expect 200 ||
    fail "a trunk outside the allow-list was dropped"
flood --bind 198.51.100.120 || fail "sip_flood.py"
flood --bind 198.51.100.70 || fail "sip_flood.py"
flood --bind 198.51.100.5 || fail "sip_flood.py"
sleep 1
BANS="$(kc htable.dump ipban)"
echo "${BANS}"
echo "${BANS}" | grep -q '198\.51\.100\.120' || fail "a flood from outside the allow-list was not banned"
if echo "${BANS}" | grep -qE '198\.51\.100\.(5|70|121)([^0-9]|$)|127\.0\.0\.1([^0-9]|$)'; then
    fail "a trunk, a listed source, a dropped source or a scanner was banned"
fi
probe --host 127.0.0.1 --port 5070 --method OPTIONS --bind 198.51.100.70 --expect 200 ||
    fail "a flood from a listed source got it dropped"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --bind 198.51.100.5 --expect 200 ||
    fail "a flood from a trunk got it dropped"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --expect 200 || fail "a flood ban affected another source"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc: banned 198.51.100.120 for 30 minutes after a flood of more than 20 requests a second' "${ALERT_LOG}" ||
        fail "the flood ban was not logged"
    [ "$(grep -c 'os-sbc: dropped [A-Z]* from 198.51.100.121:[0-9]*, not on the remote-phone allow-list' "${ALERT_LOG}")" -eq 1 ] ||
        fail "drops outside the allow-list were not logged exactly once"
    [ "$(grep -c "os-sbc: dropped [A-Z]* from 127.0.0.1:[0-9]*, a scanner's User-Agent" "${ALERT_LOG}")" -eq 1 ] ||
        fail "scanner drops were not logged exactly once"
fi
echo ">>> Live view helper against this Kamailio (T-MON-1, DES-SBC-0003)"
live() { "${PY}" "${SCRIPTS}/live.py" "$@" --config "${SRC}/tests/fixtures/config/enabled.xml"; }
LIVE_BANS="$(live bans)" || fail "live.py bans"
LIVE_STATS="$(live stats)" || fail "live.py stats"
LIVE_CALLS="$(live calls)" || fail "live.py calls"
echo "${LIVE_BANS}"; echo "${LIVE_STATS}"; echo "${LIVE_CALLS}"
"${PY}" - "${LIVE_BANS}" "${LIVE_STATS}" "${LIVE_CALLS}" <<'CHECK' || fail "live view output"
import json, sys, time
bans, stats, calls = (json.loads(a) for a in sys.argv[1:4])
banned = {b["address"]: b for b in bans["bans"]}
assert bans["status"] == "ok" and bans["ban_minutes"] == 30, bans
assert {"198.51.100.66", "198.51.100.68", "198.51.100.69", "198.51.100.120"} <= set(banned), banned
for ban in banned.values():
    assert abs(ban["since"] - time.time()) < 600 and ban["until"] == ban["since"] + 1800, ban
assert stats["kamailio"] == "running" and stats["rtpproxy"] == "running", stats
s = stats["stats"]
assert s["banned_sources"] >= 4 and s["active_calls"] == 0 and s["sip_requests"] > 0, s
# Six INVITEs failed (486: trunk, phone, the two over TCP of #152, the #122
# ACK check, PBX to phone) and three were challenged (401), which are not failures.
assert s["failed_calls"] == 6, s
assert calls == {"status": "ok", "total": 0, "calls": []}, calls
CHECK
ls -l /var/run/kamailio
for LEFT in /var/run/kamailio/sbc_live_*; do
    [ ! -e "${LEFT}" ] || fail "live.py left a reply FIFO behind: ${LEFT}"
done
[ "$(stat -f %Sp /var/run/kamailio/kamailio_rpc.fifo)" = "prw-------" ] || fail "the JSON-RPC FIFO is not 0600"
echo ">>> Toll fraud (I-SEC-5, I-SEC-6, I-SEC-7, I-SEC-10; DES-SBC-0004)"
# After the live view's counts above: these calls add failed dialogs.
SBC_LAN=127.0.0.4 SBC_WAN=127.0.0.1 SBC_PORT=5070 PBX=192.0.2.20 TRUNK=198.51.100.5 \
    BAN_SOURCES="198.51.100.80 198.51.100.81" ALERT_LOG="${ALERT_LOG}" sh "${SRC}/tests/check_fraud.sh" ||
    fail "toll-fraud checks"
LIVE_TRUNKS="$(live trunks)" || fail "live.py trunks"
echo "${LIVE_TRUNKS}"
"${PY}" - "${LIVE_TRUNKS}" <<'CHECK' || fail "live view Trunks table"
import json, sys
out = json.loads(sys.argv[1])
assert out["status"] == "ok", out
(trunk,) = out["trunks"]
# 8 calls let through and 19 refused by check_fraud.sh (the REFER is not a call); the ringing calls have ended.
# The stand-in carrier answers the trunk-health pings, so the trunk is up (#188).
assert trunk == {"name": "Carrier A", "outbound_now": 0, "concurrent_limit": 2, "last_hour": 8,
                 "hourly_limit": 8, "refused_last_hour": 19, "health": "up"}, trunk
assert out["outbound_block"] is False, out
CHECK
echo ">>> Per-source call limit (S-4 in CI; #106, DES-SBC-0004 section 11)"
# The enabled fixture allows 2 calls at once per source. "ring" makes the
# stand-in PBX ring for 4 seconds, so the calls hold their places.
for A in 82 83; do
    ifconfig lo0 alias "198.51.100.${A}/32"
done
phone() {
    probe --host 127.0.0.1 --port 5070 --method INVITE --bind "$1" --to sip:ring@127.0.0.1 --expect "$2" ||
        fail "INVITE from $1: expected $2"
}
phone 198.51.100.82 180
phone 198.51.100.82 180
phone 198.51.100.82 503
phone 198.51.100.83 180
LIVE_SOURCES="$(live sources)" || fail "live.py sources"
echo "${LIVE_SOURCES}"
"${PY}" - "${LIVE_SOURCES}" <<'CHECK' || fail "live view busiest sources"
import json, sys
out = json.loads(sys.argv[1])
assert out == {"status": "ok", "limit": 2, "refused_last_hour": 1, "total": 2, "sources": [
    {"address": "198.51.100.82", "calls": 2}, {"address": "198.51.100.83", "calls": 1}]}, out
CHECK
sleep 6
# The ringing calls ended with 486: their places are free again.
probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.82 --expect 486 ||
    fail "a source's places were not freed when its calls ended"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc ALERT limit-source: source 198.51.100.82, calls 2, limit 2$' "${ALERT_LOG}" ||
        fail "no limit-source alert"
    if grep -q 'os-sbc: banned 198.51.100.8[23] ' "${ALERT_LOG}"; then
        fail "the per-source limit led to a ban"
    fi
fi
echo ">>> Kill switch (I-SEC-8 in CI, T-FRAUD-4; #102, DES-SBC-0004 section 6)"
# What configd runs after the API saves the setting. The hourly limit is
# used up by now, so a call that passes the kill switch gets 503, not 486.
ob() { "${PY}" "${SCRIPTS}/outbound.py" "$1"; }
pbx() {
    probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method "$1" \
        --uri "sip:$2@198.51.100.5:5060" --expect "$3" || fail "$1 to $2: expected $3"
}
ob on | tee /dev/stderr | grep -qF '"applied": true' || fail "outbound.py on was not applied"
pbx INVITE 2125551234 403
pbx MESSAGE 2125551234 403
pbx INVITE 911 486
pbx INVITE +1911 486
live trunks | grep -qF '"outbound_block": true' || fail "the live view does not show the kill switch on"
ob off | grep -qF '"applied": true' || fail "outbound.py off was not applied"
pbx INVITE 2125551234 503
live trunks | grep -qF '"outbound_block": false' || fail "the live view does not show the kill switch off"
if ob maybe 2>/dev/null; then
    fail "outbound.py took a value other than on or off"
fi
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc ALERT kill-switch: on, outbound trunk calls are blocked' "${ALERT_LOG}" || fail "no alert for turning it on"
    grep -q 'os-sbc ALERT kill-switch: off, outbound trunk calls are allowed again' "${ALERT_LOG}" || fail "no alert for turning it off"
    grep -q 'os-sbc ALERT kill-switch: trunk 198.51.100.5, INVITE refused while outbound calls are blocked, from probe$' "${ALERT_LOG}" ||
        fail "no alert for a call refused by the kill switch"
fi
kc htable.delete ipban 198.51.100.66 || fail "kamcmd htable.delete"
probe --host 127.0.0.1 --port 5070 --method OPTIONS --bind 198.51.100.66 --expect 200 ||
    fail "the ban was not lifted"
grep -q 'os-sbc: banned 198.51.100.66 for 30 minutes' /var/log/messages ||
    echo "note: the ban alert is not in /var/log/messages (syslog may not record local0 here)"
kill "${RESPONDER_PID}"
RESPONDER_PID=""
cat /tmp/sip_responder.log

echo ">>> Advertised external address (FR-SBC-NET-0002)"
SOCKETS="$(kamcmd -s unix:/var/run/kamailio/kamailio_ctl corex.list_sockets 2>&1 || true)"
echo "${SOCKETS}" | grep -E 'ADDRLIST|ADVERTISE|203' | head -n 6 || true
echo "${SOCKETS}" | grep -q '203.0.113.10' || fail "Kamailio does not advertise 203.0.113.10"
ps -axww -o args | grep '[r]tpproxy' | tee /dev/stderr | grep -q -- '-A 127.0.0.3/203.0.113.10' ||
    fail "rtpproxy does not advertise 127.0.0.3/203.0.113.10"

echo ">>> Running as unprivileged users"
ps -axo user,comm | awk '$2 == "kamailio" { print $1 }' | sort -u | grep -qx kamailio || fail "Kamailio not running as kamailio"
if ps -axo user,comm | awk '$2 == "kamailio" { print $1 }' | grep -qx root; then
    fail "a Kamailio process runs as root"
fi

echo ">>> Business hours (I-SEC-9 in CI, T-FRAUD-5; #102, DES-SBC-0004 section 9)"
# The enabled fixture renders trunk A's hours but leaves them off, so the
# toll-fraud checks above work at any time of day. Here the rendered config
# gets a window on a day that isn't today, or all of today, and Kamailio is
# restarted for each case. Kamailio and date(1) both read the system zone.
CFG=/usr/local/etc/kamailio/kamailio.cfg
cp "${CFG}" /tmp/kamailio.cfg.hours
DAYS="MO TU WE TH FR SA SU"
TODAY="$(echo ${DAYS} | cut -d' ' -f "$(date +%u)")"
OTHER="$(echo ${DAYS} | cut -d' ' -f "$(( $(date +%u) % 7 + 1 ))")"
hours() {
    sed -e "s/^\( *\$var(hours_action) = \)0;/\1$1;/" \
        -e "s/^\( *\$var(hours_rule) = \)\".*\";/\1\"$2\";/" /tmp/kamailio.cfg.hours > "${CFG}"
    grep -q "hours_action) = $1;" "${CFG}" || fail "could not set business hours in the rendered config"
    "${SBC}" restart > /dev/null
    sleep 2
}
"${PY}" "${SRC}/tests/sip_responder.py" carrier=198.51.100.5:5060 > /tmp/sip_responder.log 2>&1 &
RESPONDER_PID=$!
sleep 1
hours 2 "20200106T080000|PT10H0M|weekly|||${OTHER}"
pbx INVITE 2125551234 403
pbx MESSAGE 2125551234 403
pbx INVITE 911 486
hours 1 "20200106T080000|PT10H0M|weekly|||${OTHER}"
pbx INVITE 2125551234 486
hours 2 "20200106T000000|PT24H0M|weekly|||${TODAY}"
pbx INVITE 2125551234 486
kill "${RESPONDER_PID}"
RESPONDER_PID=""
cp /tmp/kamailio.cfg.hours "${CFG}"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc ALERT after-hours: trunk 198.51.100.5, INVITE refused outside business hours, from probe$' "${ALERT_LOG}" ||
        fail "no alert for a call refused outside business hours"
    grep -q 'os-sbc ALERT after-hours: trunk 198.51.100.5, INVITE outside business hours let through, from probe$' "${ALERT_LOG}" ||
        fail "no alert for a call let through outside business hours"
fi

echo ">>> Restart when idle (I-SVC-3 in CI, T-SVC-2; #111, DES-SBC-0001 section 2.1)"
# The business-hours case left Kamailio running an edited config, and the
# original is back on disk: just like an upgrade that rendered new files.
rs() { "${PY}" "${SCRIPTS}/restart.py" "$@"; }
[ -s /var/run/sbc/running.sha256 ] || fail "setup.sh did not record the running configuration"
RS="$(rs status)" || fail "restart.py status"
echo "${RS}"
echo "${RS}" | grep -qF '"stale": true' || fail "a config changed on disk is not reported as stale"
echo "${RS}" | grep -qF '"pending": false' || fail "pending without a waiting helper"
# The pid file daemon(8) keeps locked tells the pages a restart is pending.
daemon -f -p /var/run/sbc/restart-wait.pid "${PY}" "${SCRIPTS}/restart.py" wait --interval 600
sleep 1
rs status | tee /dev/stderr | grep -qF '"pending": true' || fail "a waiting helper is not reported as pending"
kill "$(cat /var/run/sbc/restart-wait.pid)"
sleep 1
rs status | grep -qF '"pending": false' || fail "still pending after the helper ended"
# configd isn't here: a stand-in runs what "configctl sbc restart" runs.
STUB=""
if [ ! -x /usr/local/sbin/configctl ]; then
    STUB=/usr/local/sbin/configctl
    printf '#!/bin/sh\n[ "$1" = sbc ] && exec %s "$2"\nexit 1\n' "${SBC}" > "${STUB}"
    chmod 755 "${STUB}"
fi
# Not timeout(1): FreeBSD's makes itself the reaper of everything below it,
# so it waits for the Kamailio and rtpproxy that the stand-in starts, and
# kills them at the deadline. On OPNsense configd starts them instead.
"${PY}" "${SCRIPTS}/restart.py" wait --interval 1 --settle 1 > /tmp/restart-wait.out 2>&1 &
WAIT_PID=$!
WAITED_FOR=0
while kill -0 "${WAIT_PID}" 2>/dev/null && [ "${WAITED_FOR}" -lt 120 ]; do
    sleep 1
    WAITED_FOR=$((WAITED_FOR + 1))
done
if kill -0 "${WAIT_PID}" 2>/dev/null; then
    kill "${WAIT_PID}"
    fail "restart.py wait did not restart an idle SBC within 2 minutes: $(rs status)"
fi
[ -z "${STUB}" ] || rm -f "${STUB}"
WAITED="$(cat /tmp/restart-wait.out)"
echo "${WAITED} after ${WAITED_FOR} s"
[ "${WAITED}" = "restarted" ] || fail "restart.py wait: ${WAITED}"
sleep 2
[ "$("${SBC}" status)" = "sbc is running" ] || fail "the SBC is not running after the restart"
rs status | tee /dev/stderr | grep -qF '"stale": false' || fail "still stale after the restart"
[ "$(rs wait --interval 1 --settle 1)" = "up to date" ] || fail "restart.py wait on an up-to-date SBC"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc: restarting the SBC to load the upgraded configuration' "${ALERT_LOG}" ||
        fail "the restart was not logged"
fi

echo ">>> Topology hiding (I-SEC-2 in CI; #104, #146, DES-SBC-0001 4.7, ADR-SBC-0018, ADR-SBC-0019)"
# After the restart above, so no earlier call counts against the trunk's
# limits. The stand-in PBX sends what the lab capture found FreePBX sending
# (RES-SBC-0010): private From and To hosts, its own Via and Contact, its
# product name and s=Asterisk. None of it, nor the SBC's LAN address, may
# reach the carrier or the phone, and what they see is the advertised
# address (203.0.113.10), not the WAN address (127.0.0.1). Identity headers
# (ADR-SBC-0019, #146): the PBX's P-Asserted-Identity and
# P-Preferred-Identity reach a carrier with the advertised address as host and
# the number, display name, parameters and tel: entry kept, and never reach a
# phone. The stand-in PBX's replies carry them too (sip_responder.py --pbx).
LEAKS='192\.0\.2\.20|127\.0\.0\.[34]|10\.20\.30\.|pbx\.local|FPBX|Asterisk|alias=|sbco='
FPBX_UA='User-Agent: FPBX-17.0.35(22.12.0)'
PAI='P-Asserted-Identity: "Lab, <test>" <sip:7999@10.20.30.42;user=phone>, <tel:+12125550199>'
PPI='P-Preferred-Identity: <sip:7999@pbx.local:5060>'
"${PY}" "${SRC}/tests/sip_responder.py" --answer --dump carrier=198.51.100.5:5060 > /tmp/th_carrier.log 2>&1 &
TH_CARRIER=$!
"${PY}" "${SRC}/tests/sip_responder.py" --answer --pbx --dump pbx=192.0.2.20:5060 \
    > /tmp/th_pbx.log 2>&1 &
TH_PBX=$!
"${PY}" "${SRC}/tests/sip_responder.py" --dump phone=127.0.0.1:40001 > /tmp/th_phone.log 2>&1 &
TH_PHONE=$!
sleep 1
th_fail() {
    kill "${TH_CARRIER}" "${TH_PBX}" "${TH_PHONE}" 2>/dev/null || true
    for LOG in /tmp/th_carrier.log /tmp/th_pbx.log /tmp/th_phone.log; do
        echo "--- ${LOG}"
        cat "${LOG}"
    done
    fail "$@"
}
# Status lines are skipped: the stand-ins' reason phrases name the address
# they heard from (for the routing checks above), and Kamailio passes a
# reason phrase on as it is. A real PBX's say "OK". Headers and SDP are all
# checked.
no_leaks() {
    if grep -nE "${LEAKS}" "$2" | grep -vE '^[0-9]+:(  \| )?SIP/2\.0 [0-9]{3} |^[0-9]+:[A-Z]+ -> SIP/2\.0 '; then
        th_fail "$1: the lines above reached the WAN side"
    fi
}
has() { grep -qF -- "$2" "$3" || th_fail "$1: no '$2'"; }

# Outbound: the PBX calls through the trunk, then hangs up itself.
OUT="$(probe --host 127.0.0.4 --port 5070 --bind 192.0.2.20 --method INVITE \
    --uri 'sip:2125550100@198.51.100.5:5060' --to 'sip:2125550100@pbx.local' --from-host 10.20.30.40 \
    --header "${FPBX_UA}" --header "${PAI}" --header "${PPI}" --sdp Asterisk --expect 200 --dialog --dump)" ||
    th_fail "outbound call: ${OUT}"
echo "${OUT}"
echo "${OUT}" > /tmp/th_pbx_side.txt
has "outbound, PBX side" 'BYE -> SIP/2.0 200 OK' /tmp/th_pbx_side.txt
# uac gives the PBX its own From back; topos gives it a Contact at the SBC.
has "outbound, PBX side" '  | From: <sip:probe@10.20.30.40>' /tmp/th_pbx_side.txt
# The PBX sent the call to the carrier LAN address, so its in-dialog
# requests go there too (RES-SBC-0013 F-4).
grep -E '^  \| Contact: ' /tmp/th_pbx_side.txt | grep -q '127\.0\.0\.4' ||
    th_fail "outbound: the PBX's 200 OK has no Contact at the SBC's carrier LAN address"
if grep -E '^  \| Contact: ' /tmp/th_pbx_side.txt | grep -q '198\.51\.100\.5'; then
    th_fail "outbound: the carrier's Contact reached the PBX"
fi
# From the WAN socket, in the dialog too (route[WAN_SOCKET]): mhomed alone
# sent them from the LAN socket here.
for M in INVITE ACK BYE; do
    grep -qE "^carrier got ${M} .* from 127\.0\.0\.1:5070$" /tmp/th_carrier.log ||
        th_fail "outbound: the carrier got no ${M} from the WAN socket 127.0.0.1:5070"
done
no_leaks "outbound, carrier side" /tmp/th_carrier.log
has "outbound, carrier side" '  | From: <sip:probe@203.0.113.10>;tag=' /tmp/th_carrier.log
has "outbound, carrier side" '  | To: <sip:2125550100@203.0.113.10>' /tmp/th_carrier.log
has "outbound, carrier side" '  | User-Agent: os-sbc' /tmp/th_carrier.log
has "outbound, carrier side" '  | s=-' /tmp/th_carrier.log
has "outbound, carrier side" \
    '  | P-Asserted-Identity: "Lab, <test>" <sip:7999@203.0.113.10;user=phone>, <tel:+12125550199>' /tmp/th_carrier.log
has "outbound, carrier side" '  | P-Preferred-Identity: <sip:7999@203.0.113.10>' /tmp/th_carrier.log
has "outbound, carrier side" '  | c=IN IP4 203.0.113.10' /tmp/th_carrier.log
grep -E '^  \| Contact: ' /tmp/th_carrier.log | grep -q '203\.0\.113\.10' ||
    th_fail "outbound: the carrier did not get a Contact at the advertised address"

# Inbound: the carrier calls the PBX, which answers as FreePBX does; the
# carrier hangs up.
OUT="$(probe --host 127.0.0.1 --port 5070 --bind 198.51.100.5 --method INVITE --sdp carrier \
    --expect 200 --dialog --dump)" || th_fail "inbound call: ${OUT}"
echo "${OUT}"
echo "${OUT}" > /tmp/th_wan_side.txt
has "inbound, carrier side" 'BYE -> SIP/2.0 200 OK' /tmp/th_wan_side.txt
no_leaks "inbound, carrier side" /tmp/th_wan_side.txt
has "inbound, carrier side" '  | Server: os-sbc' /tmp/th_wan_side.txt
has "inbound, carrier side" '  | User-Agent: os-sbc' /tmp/th_wan_side.txt
has "inbound, carrier side" '  | s=-' /tmp/th_wan_side.txt

# The same call padded past 1300 bytes (I-PBX-1, #152): the INVITE reaches
# the PBX over TCP from the carrier LAN address, the PBX's Contact then
# says transport=tcp, and the ACK and BYE follow over TCP, from the LAN
# address: the PBX accepts in-dialog requests by dialog (RES-SBC-0013 F-5).
OUT="$(probe --host 127.0.0.1 --port 5070 --bind 198.51.100.5 --method INVITE --sdp carrier \
    --header "X-Pad: $(printf '%01300d' 0)" --expect 200 --dialog)" || th_fail "inbound call over TCP: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'BYE -> SIP/2.0 200 OK' || th_fail "inbound call over TCP: the BYE got no 200"
grep -qE '^pbx got INVITE .* over TCP from 127\.0\.0\.4:[0-9]+$' /tmp/th_pbx.log ||
    th_fail "inbound call over TCP: the PBX got no INVITE over TCP from the carrier LAN address"
for M in ACK BYE; do
    grep -qE "^pbx got ${M} sip:pbx@192\.0\.2\.20:5060;transport=tcp .* over TCP from 127\.0\.0\.3:" /tmp/th_pbx.log ||
        th_fail "inbound call over TCP: the PBX got no ${M} over TCP from the SBC's LAN address"
done
# The PBX's 200 OK named the answering party with internal hosts.
has "inbound, carrier side" '  | P-Asserted-Identity: "Lab test" <sip:7999@203.0.113.10>' /tmp/th_wan_side.txt
has "inbound, carrier side" '  | P-Preferred-Identity: sip:7999@203.0.113.10' /tmp/th_wan_side.txt
grep -E '^  \| Contact: ' /tmp/th_wan_side.txt | grep -q '203\.0\.113\.10' ||
    th_fail "inbound: the 200 OK has no Contact at the advertised address"
for M in INVITE ACK BYE; do
    grep -q "^pbx got ${M} " /tmp/th_pbx.log || th_fail "inbound: the PBX got no ${M}"
done

# Glare (#178): the carrier's re-INVITE gets 491 from the PBX. The call
# stays up, so its relay session must too; the BYE then deletes it. Before
# the fix the failure route deleted the session of the call that was up.
"${PY}" "${SRC}/tests/sip_probe.py" --host 127.0.0.1 --port 5070 --bind 198.51.100.5 --method INVITE \
    --to 'sip:glare@203.0.113.10' --sdp carrier --expect 200 --dialog --reinvite 491 --linger 3 \
    > /tmp/th_glare.txt 2>&1 &
GLARE=$!
sleep 1.5
GLARE_STATS="$(live stats)" || th_fail "live.py stats during the glare call"
wait "${GLARE}" || th_fail "glare call: $(cat /tmp/th_glare.txt)"
cat /tmp/th_glare.txt
grep -q 're-INVITE -> SIP/2.0 491 ' /tmp/th_glare.txt || th_fail "glare call: the carrier did not get the PBX's 491"
echo "${GLARE_STATS}" | grep -q '"relay_sessions": 1' ||
    th_fail "a refused re-INVITE deleted the relay session of a call that is up: ${GLARE_STATS}"
GLARE_STATS="$(live stats)" || th_fail "live.py stats after the glare call"
echo "${GLARE_STATS}" | grep -q '"relay_sessions": 0' || th_fail "the glare call's BYE left its relay session: ${GLARE_STATS}"

# The PBX's qualify of a registered phone, From its management address.
U='sip:1001@127.0.0.3:5070;alias=127.0.0.1~40001~1;sbco=10.0.0.5~5070;line=x'
OUT="$(probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method OPTIONS --uri "${U}" \
    --from-host 10.20.30.41 --header "${FPBX_UA}" --header "${PAI}" --header "${PPI}" --expect 200 --show From)" ||
    th_fail "qualify: ${OUT}"
echo "${OUT}"
grep -q '^phone got OPTIONS sip:1001@10.0.0.5:5070;line=x ' /tmp/th_phone.log || th_fail "qualify: the phone got no OPTIONS"
no_leaks "qualify, phone side" /tmp/th_phone.log
has "qualify, phone side" '  | From: <sip:probe@203.0.113.10>;tag=' /tmp/th_phone.log
has "qualify, phone side" '  | To: <sip:1001@203.0.113.10;line=x>' /tmp/th_phone.log
has "qualify, phone side" '  | User-Agent: os-sbc' /tmp/th_phone.log
grep -E '^  \| Contact: ' /tmp/th_phone.log | grep -q '203\.0\.113\.10' ||
    th_fail "qualify: the phone did not get a Contact at the advertised address"
no_identity() {
    if grep -nE '^  \| P-(Asserted|Preferred)-Identity:' "$2"; then
        th_fail "$1: identity headers reached a phone (ADR-SBC-0019)"
    fi
}
no_identity "qualify, phone side" /tmp/th_phone.log

# A remote phone calls the PBX and sends it a MESSAGE: the PBX's replies
# (onreply_route MANAGE_REPLY and PBX_REPLY) reach the phone without
# identity headers.
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --uri 'sip:7000@127.0.0.1:5070' \
    --expect 200 --dialog --dump)" || th_fail "phone call: ${OUT}"
echo "${OUT}"
echo "${OUT}" > /tmp/th_phone_call.txt
has "phone call" 'BYE -> SIP/2.0 200 OK' /tmp/th_phone_call.txt
OUT="$(probe --host 127.0.0.1 --port 5070 --method MESSAGE --uri 'sip:7000@127.0.0.1:5070' \
    --expect 200 --dump)" || th_fail "phone MESSAGE: ${OUT}"
echo "${OUT}"
echo "${OUT}" >> /tmp/th_phone_call.txt
# Identity only: which socket requests to the PBX leave from isn't pinned
# here (ROADMAP parking lot), and MANAGE_REPLY's SDP handling depends on it.
no_identity "phone call, phone side" /tmp/th_phone_call.txt

kill "${TH_CARRIER}" "${TH_PBX}" "${TH_PHONE}"
# The BYEs ended both dialogs: Kamailio keeps an ended one listed in state 5
# ("ending") for 4 to 6 seconds (DES-SBC-0003, RES-SBC-0006 F-3).
live calls | tee /dev/stderr | "${PY}" -c '
import json, sys
calls = json.load(sys.stdin)["calls"]
sys.exit(0 if all(c["state"] == "ending" for c in calls) else 1)' ||
    th_fail "a call is still up after its BYE"

echo ">>> sbc.sh stop"
"${SBC}" stop
[ ! -e /var/run/sbc/running.sha256 ] || fail "sbc.sh stop left running.sha256 behind"
rs status | grep -qF '"stale": false' || fail "a stopped SBC is reported as stale"
STATUS="$("${SBC}" status)"
echo "${STATUS}"
[ "${STATUS}" = "sbc is not running" ] || fail "status after stop: ${STATUS}"

echo ">>> Carrier media relay (#107, ADR-SBC-0020)"
# The media-networks fixture: trunk A lists media networks, so its calls use
# a second rtpproxy on 32000-32999 with its control socket on 7723, while
# phone calls stay on the main relay.
cp "${SRC}/src/etc/rc.d/rtpproxy_carrier" /usr/local/etc/rc.d/rtpproxy_carrier
chmod 755 /usr/local/etc/rc.d/rtpproxy_carrier
cp "${SRC}/work/render/media-networks/usr/local/etc/kamailio/kamailio.cfg" /usr/local/etc/kamailio/kamailio.cfg
cp "${SRC}/work/render/media-networks/usr/local/etc/kamailio/dispatcher.list" /usr/local/etc/kamailio/dispatcher.list
printf 'SBC_CARRIER_RELAY="1"\nSBC_CARRIER_RTP_MIN="32000"\nSBC_CARRIER_RTP_MAX="32999"\n' >> /usr/local/etc/sbc/sbc.conf
"${SBC}" start || fail "sbc.sh start with the carrier media relay"
sleep 2
STATUS="$("${SBC}" status)"
[ "${STATUS}" = "sbc is running" ] || fail "status with the carrier media relay: ${STATUS}"
sockstat -l -P udp | grep rtpproxy | grep -q '127.0.0.1:7723' || fail "carrier media relay control socket not on 127.0.0.1:7723"
ps -axww -o args | grep '[r]tpproxy.*127.0.0.1:7723' | tee /dev/stderr |
    grep -q -- '-m 32000 -M 32999' || fail "carrier media relay not on 32000-32999"
# What Kamailio thinks of its two relays: a relay it marked disabled at
# start is skipped for a minute (rtpproxy_disable_tout).
kc rtpproxy.list || echo "note: rtpproxy.list not available"
carrier_fail() {
    kc rtpproxy.list || true
    grep -v 'probe_max_\|rtpp_test' "${ALERT_LOG}" 2>/dev/null | tail -n 20 || true
    # rtpproxy logs each session it creates or deletes, with its own pid.
    grep -h 'rtpproxy' /var/log/messages /var/log/daemon.log 2>/dev/null | tail -n 60 || true
    fail "$*"
}
# Active sessions while a call rings: the responder answers a user starting
# "ring" with 180, and 486 only 4 seconds later.
active() {
    "${PY}" - "$1" <<'INFO'
import os, socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(2)
# A fresh cookie each time: rtpproxy replays its cached reply to a cookie
# it saw in the last 35 seconds.
cookie = "ci" + os.urandom(4).hex()
s.sendto(f"{cookie} I".encode(), ("127.0.0.1", int(sys.argv[1])))
reply = s.recv(4096).decode().split(" ", 1)[1]
print(reply.replace("\n", "; "), file=sys.stderr)
for line in reply.splitlines():
    if line.startswith("active sessions:"):
        print(int(line.split(":")[1]))
INFO
}
"${PY}" "${SRC}/tests/sip_responder.py" pbx=192.0.2.20:5060 \
    carrier=198.51.100.5:5060 > /tmp/sip_responder.log 2>&1 &
RESPONDER_PID=$!
sleep 1
probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.5 --uri 'sip:ring-carrier@127.0.0.1:5070' \
    --sdp carrier --expect 486 --timeout 8 > /tmp/carrier_call.txt 2>&1 &
CALL=$!
sleep 1.5
MAIN="$(active 7722)"
CARRIER="$(active 7723)"
wait "${CALL}" || fail "ringing trunk INVITE with media networks: $(cat /tmp/carrier_call.txt)"
echo "trunk call ringing: main ${MAIN} active, carrier ${CARRIER} active"
[ "${CARRIER}" -eq 1 ] && [ "${MAIN}" -eq 0 ] || carrier_fail "the trunk call did not use the carrier media relay"
probe --host 127.0.0.1 --port 5070 --method INVITE --uri 'sip:ring-phone@127.0.0.1:5070' \
    --sdp phone --expect 486 --timeout 8 > /tmp/phone_call.txt 2>&1 &
CALL=$!
sleep 1.5
MAIN="$(active 7722)"
CARRIER="$(active 7723)"
wait "${CALL}" || fail "ringing phone INVITE with the carrier media relay on: $(cat /tmp/phone_call.txt)"
echo "phone call ringing: main ${MAIN} active, carrier ${CARRIER} active"
[ "${MAIN}" -eq 1 ] && [ "${CARRIER}" -eq 0 ] || carrier_fail "the phone call did not use the main relay"
kill "${RESPONDER_PID}"
RESPONDER_PID=""
live stats | tee /dev/stderr | "${PY}" -c '
import json, sys
stats = json.load(sys.stdin)
sys.exit(0 if stats.get("carrier_relay") == "running" else 1)' || fail "live view does not see the carrier media relay"
"${SBC}" stop
/usr/local/etc/rc.d/rtpproxy_carrier onestatus > /dev/null 2>&1 && fail "sbc.sh stop left the carrier media relay running"

echo ">>> SIP over TLS (I-SEC-3, I-SEC-14, I-SEC-15 in CI; #105, ADR-SBC-0021)"
# The tls fixture: TLS on 5071 with the certificate "sbccert", trunk B over
# TCP (198.51.100.6), C over TLS with the certificate check on
# (sip.tls.example.net) and D over TLS with it off (198.51.100.8:5062). The
# certificate is made here and put in /conf/config.xml as System > Trust
# keeps it; this VM's Kamailio is FreeBSD's, without the name check backport.
PKI=/tmp/sbc-pki
rm -rf "${PKI}"
mkdir -p "${PKI}" /conf
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj '/CN=os-sbc CI CA' \
    -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "${PKI}/ca.key" -out "${PKI}/ca.crt" 2>/dev/null
sbc_cert() {
    openssl req -newkey rsa:2048 -nodes -subj "/CN=$1" -keyout "${PKI}/$1.key" -out "${PKI}/$1.csr" 2>/dev/null
    printf 'subjectAltName=DNS:%s,IP:127.0.0.1\nextendedKeyUsage=serverAuth,clientAuth\n' "$1" > "${PKI}/$1.ext"
    openssl x509 -req -in "${PKI}/$1.csr" -CA "${PKI}/ca.crt" -CAkey "${PKI}/ca.key" -CAcreateserial \
        -days 30 -extfile "${PKI}/$1.ext" -out "${PKI}/$1.crt" 2>/dev/null
}
sbc_cert sbc.test
sbc_cert carrier.test
"${PY}" "${SRC}/tests/tls_config.py" --fixture "${SRC}/tests/fixtures/config/tls.xml" --out /conf/config.xml \
    --cert "${PKI}/sbc.test.crt" --key "${PKI}/sbc.test.key" --ca "${PKI}/ca.crt" || fail "tls_config.py"
cp "${SRC}/work/render/tls/usr/local/etc/kamailio/kamailio.cfg" /usr/local/etc/kamailio/kamailio.cfg
rm -rf /usr/local/etc/kamailio/sbc-policy
cp -R "${SRC}/work/render/tls/usr/local/etc/kamailio/sbc-policy" /usr/local/etc/kamailio/sbc-policy
printf 'SBC_TLS="1"\nSBC_TLS_CERT="sbccert"\nSBC_TLS_PORT="5071"\n' >> /usr/local/etc/sbc/sbc.conf
ifconfig lo0 alias 198.51.100.6/32
ifconfig lo0 alias 198.51.100.8/32
"${SBC}" start || fail "sbc.sh start with TLS"
sleep 2
STATUS="$("${SBC}" status)"
[ "${STATUS}" = "sbc is running" ] || fail "status with TLS: ${STATUS}"
ls -l /usr/local/etc/kamailio/tls /usr/local/etc/kamailio/tls/ca | head -n 12
grep -qx '#!define SBC_TLS' /usr/local/etc/kamailio/sbc-local.cfg || fail "setup.sh did not turn TLS on"
[ "$(stat -f '%Su:%Sg %Lp' /usr/local/etc/kamailio/tls/server.key)" = "root:kamailio 640" ] ||
    fail "server.key is not root:kamailio 0640"
sockstat -l -P tcp | grep kamailio | grep -q '127.0.0.1:5071' || fail "no Kamailio TLS listener on 127.0.0.1:5071"
if sockstat -l -P tcp | grep kamailio | grep -q '127.0.0.3:5071'; then
    fail "Kamailio listens for TLS on the internal interface"
fi
NAMECHECK=0
grep -qx '#!define SBC_TLS_NAMECHECK' /usr/local/etc/kamailio/sbc-local.cfg && NAMECHECK=1
"${PY}" "${SRC}/tests/sip_responder.py" --cert="${PKI}/carrier.test.crt" --key="${PKI}/carrier.test.key" \
    pbx=192.0.2.20:5060 carrier=198.51.100.5:5060 carrier-tcp=198.51.100.6:5060 \
    tls:carrier-tls=198.51.100.8:5062 > /tmp/sip_responder.log 2>&1 &
RESPONDER_PID=$!
sleep 1
TLSP="--tls --tls-ca ${PKI}/ca.crt --tls-name sbc.test"
# shellcheck disable=SC2086 # TLSP is several options
probe --host 127.0.0.1 --port 5071 ${TLSP} --method OPTIONS --expect 200 || fail "OPTIONS over TLS"
probe --host 127.0.0.1 --port 5071 --tls --tls-ca "${PKI}/ca.crt" --tls-name wrong.test --method OPTIONS \
    --expect tls-fail || fail "a TLS client accepted the SBC certificate for another name"
# shellcheck disable=SC2086
OUT="$(probe --host 127.0.0.1 --port 5071 ${TLSP} --method REGISTER --expect 200 --show contact \
    --contact '<sip:1011@10.0.0.21:5061;transport=tls>')" || fail "REGISTER over TLS: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -qF 'Contact: <sip:1011@10.0.0.21:5061;transport=tls>' || fail "TLS phone did not get its Contact back"
grep -qE 'stored Contact: <sip:1011@127.0.0.3:5070;alias=127.0.0.1~[0-9]+~3;sbco=10.0.0.21~5061;sbct=tls>' /tmp/sip_responder.log ||
    fail "TLS Contact not stored with alias proto 3 and sbct=tls"
# shellcheck disable=SC2086
OUT="$(probe --host 127.0.0.1 --port 5071 ${TLSP} --method REGISTER --expect 200 --show contact \
    --contact '<sips:1012@10.0.0.22:5061>')" || fail "sips: REGISTER over TLS: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -qF 'Contact: <sips:1012@10.0.0.22:5061>' || fail "the sips: phone did not get its Contact back"
grep -qE 'stored Contact: <sip:1012@127.0.0.3:5070;alias=127.0.0.1~[0-9]+~3;sbco=10.0.0.22~5061;sbcs=1' /tmp/sip_responder.log ||
    fail "sips: Contact not stored as sip: with sbcs=1"
probe --host 127.0.0.1 --port 5070 --method REGISTER --contact '<sips:1013@10.0.0.23>' --expect 400 ||
    fail "a sips: Contact over UDP was accepted"
probe --host 127.0.0.1 --port 5070 --method INVITE --uri 'sips:1001@127.0.0.1:5070' --expect 416 ||
    fail "a sips: request over UDP was not refused with 416"
for P in RTP/SAVP RTP/SAVPF UDP/TLS/RTP/SAVP; do
    probe --host 127.0.0.1 --port 5070 --method INVITE --sdp phone --sdp-proto "${P}" --expect 488 ||
        fail "an SRTP-only ${P} offer from the WAN was not refused with 488"
done
probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@198.51.100.5' \
    --sdp pbx --sdp-proto RTP/SAVPF --expect 488 || fail "an SRTP-only offer from the PBX was not refused with 488"
OUT="$(probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@198.51.100.6' \
    --expect 486)" || fail "PBX INVITE to the TCP trunk: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'carrier-tcp over TCP from 127.0.0.1:' || fail "the TCP trunk call did not go over TCP from the external address"
OUT="$(probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@198.51.100.8:5062' \
    --expect 486)" || fail "PBX INVITE to the TLS trunk with the check off: ${OUT}"
echo "${OUT}"
echo "${OUT}" | grep -q 'carrier-tls over TLS from 127.0.0.1:' || fail "the TLS trunk call did not go over TLS from the external address"
if [ "${NAMECHECK}" = 0 ]; then
    probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@sip.tls.example.net' \
        --expect 503 || fail "a TLS trunk with the check on was not refused while the name check is unavailable"
else
    echo "note: this Kamailio has the name check; trunk C (no DNS here) is not called"
fi
echo ">>> TLS certificate reload (I-SEC-12 in CI; ADR-SBC-0021 D-5)"
TR="$("${SCRIPTS}/tls.py" reload)"
[ "${TR}" = "unchanged" ] || fail "tls.py reload with nothing new: ${TR}"
sbc_cert sbc.test
"${PY}" "${SRC}/tests/tls_config.py" --fixture "${SRC}/tests/fixtures/config/tls.xml" --out /conf/config.xml \
    --cert "${PKI}/sbc.test.crt" --key "${PKI}/sbc.test.key" --ca "${PKI}/ca.crt" || fail "tls_config.py renewal"
TR="$("${SCRIPTS}/tls.py" reload)"
[ "${TR}" = "reloaded" ] || fail "tls.py reload of a renewed certificate: ${TR}"
SERIAL="$(openssl x509 -noout -serial -in "${PKI}/sbc.test.crt" | cut -d= -f2)"
echo | openssl s_client -connect 127.0.0.1:5071 -servername sbc.test 2>/dev/null |
    openssl x509 -noout -serial | grep -qi "${SERIAL}" || fail "Kamailio still serves the old certificate after tls.reload"
rs status | grep -qF '"stale": false' || fail "a reloaded certificate marked Kamailio stale"

echo ">>> Calls over TCP right after a restart: to a TCP trunk and to the PBX (I-TRK-7, I-PBX-1, #172)"
# The SBC closes its connections when it stops, so the TIME_WAIT is on its
# side. With tcp_reuse_port off a new connection takes a random port, so it
# never meets that TIME_WAIT (ADR-SBC-0022). FreeBSD keeps TIME_WAIT between
# local addresses only briefly (msl_local), and CI's peers are loopback
# aliases, so lengthen it for this case.
MSL_LOCAL="$(sysctl -n net.inet.tcp.msl_local 2>/dev/null || true)"
[ -n "${MSL_LOCAL}" ] && sysctl net.inet.tcp.msl_local=30000 > /dev/null
probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@198.51.100.6' \
    --sdp pbx --expect 486 > /dev/null || fail "PBX INVITE to the TCP trunk before the restart"
PAD="X-Pad: $(printf '%01300d' 0)"
probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.5 --header "${PAD}" --expect 486 > /dev/null ||
    fail "large trunk INVITE to the PBX before the restart"
"${SBC}" restart > /dev/null
sleep 2
netstat -an -p tcp | grep '198\.51\.100\.6\.5060' | grep TIME_WAIT ||
    fail "no TIME_WAIT towards the TCP trunk after the restart: the #172 case is not reproduced"
netstat -an -p tcp | grep '192\.0\.2\.20\.5060' | grep TIME_WAIT ||
    echo "note: no TIME_WAIT towards the PBX after the restart; the PBX leg of #172 is not reproduced here"
# Before ADR-SBC-0022 both calls failed at once with 477 (#172).
OUT="$(probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@198.51.100.6' \
    --sdp pbx --expect 486)" || fail "PBX INVITE to the TCP trunk right after a restart: ${OUT}"
echo "${OUT}" | grep -q 'carrier-tcp over TCP from 127.0.0.1:' || fail "the TCP trunk call after a restart did not go over TCP"
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.5 --header "${PAD}" --expect 486)" ||
    fail "large trunk INVITE to the PBX right after a restart: ${OUT}"
echo "${OUT}" | grep -q 'Busy pbx over TCP from 127.0.0.4:' ||
    fail "large trunk INVITE after a restart not sent to the PBX over TCP from the carrier LAN address"
RELAY="$("${PY}" "${SCRIPTS}/live.py" stats --config "${SRC}/tests/fixtures/config/enabled.xml")" || fail "live.py stats"
echo "${RELAY}" | grep -q '"relay_sessions": 0' || fail "a call after the restart left its relay session: ${RELAY}"
[ -n "${MSL_LOCAL}" ] && sysctl net.inet.tcp.msl_local="${MSL_LOCAL}" > /dev/null
kill "${RESPONDER_PID}"
RESPONDER_PID=""
"${SBC}" stop

echo ">>> Trunk health: down and up, alerts and the PBX's qualify (I-TRK-8, #188, ADR-SBC-0024)"
# The health fixture pings trunk A (UDP 5060) and trunk B (TCP 5062) on the
# stand-in carrier every 5 s; 2 misses make a trunk down. A UDP ping counts
# as missed only when its transaction times out (about 32 s), so allow for
# that. The PBX's qualify follows trunk health: no answer while both are down.
cp /usr/local/etc/sbc/sbc.conf /tmp/sbc.conf.health
sed -i '' -e '/^SBC_CARRIER_RELAY=/d' -e '/^SBC_CARRIER_RTP_M/d' /usr/local/etc/sbc/sbc.conf
cp "${SRC}/work/render/health/usr/local/etc/kamailio/kamailio.cfg" /usr/local/etc/kamailio/kamailio.cfg
cp "${SRC}/work/render/health/usr/local/etc/kamailio/dispatcher.list" /usr/local/etc/kamailio/dispatcher.list
rm -rf /usr/local/etc/kamailio/sbc-policy
cp -R "${SRC}/work/render/health/usr/local/etc/kamailio/sbc-policy" /usr/local/etc/kamailio/sbc-policy
health_live() { "${PY}" "${SCRIPTS}/live.py" trunks --config "${SRC}/tests/fixtures/config/health.xml"; }
health_is() {
    # health_is STATE SECONDS: wait until both trunks show STATE.
    N=0
    while [ "${N}" -lt "$2" ]; do
        OUT="$(health_live)"
        if [ "$(echo "${OUT}" | grep -o "\"health\": \"$1\"" | wc -l | tr -d ' ')" -eq 2 ]; then
            return 0
        fi
        sleep 2
        N=$((N + 2))
    done
    echo "${OUT}"
    kc dispatcher.list || true
    return 1
}
health_carrier() {
    "${PY}" "${SRC}/tests/sip_responder.py" --dump carrier=198.51.100.5:5060 carrierb=198.51.100.5:5062 \
        > /tmp/health_carrier.log 2>&1 &
    RESPONDER_PID=$!
}
health_carrier
sleep 1
"${SBC}" start || fail "sbc.sh start with trunk health"
sleep 2
[ "$("${SBC}" status)" = "sbc is running" ] || fail "trunk health: the SBC did not start"
ls -l /usr/local/etc/kamailio/dispatcher.list
health_is up 20 || fail "trunk health: the trunks are not up"
sleep 6
grep -qE '^carrier got OPTIONS sip:198\.51\.100\.5:5060 SIP/2\.0 from 127\.0\.0\.1:5070$' /tmp/health_carrier.log ||
    fail "trunk health: no UDP ping from the WAN socket"
grep -qE '^carrierb got OPTIONS sip:198\.51\.100\.5:5062;transport=tcp SIP/2\.0 over TCP from 127\.0\.0\.1:' /tmp/health_carrier.log ||
    fail "trunk health: no TCP ping from the WAN address"
# The public identity only (ADR-SBC-0024 point 3, ADR-SBC-0018).
grep -qE '^  \| From: <sip:os-sbc@203\.0\.113\.10>;tag=' /tmp/health_carrier.log || fail "trunk health: the ping's From"
grep -qE '^  \| User-Agent: os-sbc$' /tmp/health_carrier.log || fail "trunk health: the ping's User-Agent"
if grep -E '^  \| ' /tmp/health_carrier.log | grep -qE '127\.0\.0\.[34]|192\.0\.2\.20'; then
    fail "trunk health: a ping carries a LAN address"
fi
probe --host 127.0.0.4 --port 5070 --method OPTIONS --bind 192.0.2.20 --expect 200 ||
    fail "trunk health: the PBX's qualify while the trunks are up"
echo "--- stopping the stand-in carrier"
kill "${RESPONDER_PID}"
RESPONDER_PID=""
health_is down 75 || fail "trunk health: the trunks did not go down"
probe --host 127.0.0.4 --port 5070 --method OPTIONS --bind 192.0.2.20 --expect none --timeout 2 ||
    fail "trunk health: the PBX's qualify was answered while every trunk is down"
probe --host 127.0.0.3 --port 5070 --method OPTIONS --bind 192.0.2.20 --expect none --timeout 2 ||
    fail "trunk health: the PBX's qualify to the LAN address was answered while every trunk is down"
echo "--- starting the stand-in carrier again"
health_carrier
health_is up 30 || fail "trunk health: the trunks did not come back up"
probe --host 127.0.0.4 --port 5070 --method OPTIONS --bind 192.0.2.20 --expect 200 ||
    fail "trunk health: the PBX's qualify after the trunks came back"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    for PORT in 5060 5062; do
        grep -qF "os-sbc ALERT trunk-down: trunk 198.51.100.5:${PORT} is down: 2 pings in a row got no answer, a timeout or a 5xx" "${ALERT_LOG}" ||
            fail "trunk health: no down alert for port ${PORT}"
        grep -qF "os-sbc ALERT trunk-up: trunk 198.51.100.5:${PORT} is up again: it answers the SBC's pings" "${ALERT_LOG}" ||
            fail "trunk health: no up alert for port ${PORT}"
    done
fi
kill "${RESPONDER_PID}"
RESPONDER_PID=""
"${SBC}" stop
cp /tmp/sbc.conf.health /usr/local/etc/sbc/sbc.conf

echo ">>> Carrier LAN address not on the internal interface: nothing starts (ADR-SBC-0022)"
cp /usr/local/etc/sbc/sbc.conf /tmp/sbc.conf.saved
sed -i '' 's/^SBC_CARRIER_IP=.*/SBC_CARRIER_IP="127.0.0.9"/' /usr/local/etc/sbc/sbc.conf
if "${SCRIPTS}/setup.sh" 2> /tmp/setup-carrier.err; then
    fail "setup.sh accepted a carrier LAN address that is not on the internal interface"
fi
cat /tmp/setup-carrier.err
grep -q 'carrier LAN address 127.0.0.9 is not on lo1' /tmp/setup-carrier.err || fail "setup.sh did not say why it refused"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc: carrier LAN address 127.0.0.9 is not on lo1' "${ALERT_LOG}" ||
        fail "setup.sh's refusal did not reach the SBC log (#185, I-SVC-8)"
fi
grep -qx 'kamailio_enable="NO"' /etc/rc.conf.d/kamailio || fail "kamailio left enabled without its carrier LAN address"

echo ">>> Trunks without a carrier LAN address: phones work, carrier calls refused (ADR-SBC-0022 point 7)"
cp /tmp/sbc.conf.saved /usr/local/etc/sbc/sbc.conf
sed -i '' -e 's/^SBC_CARRIER_IP=.*/SBC_CARRIER_IP=""/' -e '/^SBC_CARRIER_RELAY=/d' -e '/^SBC_TLS/d' /usr/local/etc/sbc/sbc.conf
cp "${SRC}/work/render/no-carrier/usr/local/etc/kamailio/kamailio.cfg" /usr/local/etc/kamailio/kamailio.cfg
cp "${SRC}/work/render/no-carrier/usr/local/etc/kamailio/dispatcher.list" /usr/local/etc/kamailio/dispatcher.list
rm -rf /usr/local/etc/kamailio/sbc-policy
cp -R "${SRC}/work/render/no-carrier/usr/local/etc/kamailio/sbc-policy" /usr/local/etc/kamailio/sbc-policy
"${SCRIPTS}/setup.sh" > /dev/null 2> /tmp/setup-nocarrier.err || fail "setup.sh without a carrier LAN address: $(cat /tmp/setup-nocarrier.err)"
grep -q 'trunks are enabled but no carrier LAN address is set' /tmp/setup-nocarrier.err ||
    fail "setup.sh did not log the missing carrier LAN address"
if [ -s "${ALERT_LOG}" ]; then
    sleep 1
    grep -q 'os-sbc: trunks are enabled but no carrier LAN address is set' "${ALERT_LOG}" ||
        fail "setup.sh's missing-address notice did not reach the SBC log (#185, I-SVC-8)"
fi
"${SBC}" start || fail "sbc.sh start without a carrier LAN address"
sleep 2
"${PY}" "${SRC}/tests/sip_responder.py" pbx=192.0.2.20:5060 carrier=198.51.100.5:5060 > /tmp/sip_responder.log 2>&1 &
RESPONDER_PID=$!
sleep 1
probe --host 127.0.0.1 --port 5070 --method INVITE --bind 198.51.100.5 --expect 503 ||
    fail "a carrier call without a carrier LAN address was not refused"
probe --host 127.0.0.3 --port 5070 --bind 192.0.2.20 --method INVITE --uri 'sip:2125551234@198.51.100.5' \
    --expect 503 || fail "a call to a carrier without a carrier LAN address was not refused"
OUT="$(probe --host 127.0.0.1 --port 5070 --method INVITE --expect 486)" || fail "phone INVITE without a carrier LAN address: ${OUT}"
echo "${OUT}" | grep -q 'Busy pbx from 127.0.0.3:' || fail "phone INVITE without a carrier LAN address did not reach the PBX"
[ "$(grep -c '^pbx got INVITE ' /tmp/sip_responder.log)" -eq 1 ] ||
    fail "a carrier call without a carrier LAN address reached the PBX"
# The trunk-health pings reach it (#188); calls must not.
grep -q '^carrier got INVITE ' /tmp/sip_responder.log && fail "a call reached the carrier without a carrier LAN address"
kill "${RESPONDER_PID}"
RESPONDER_PID=""
"${SBC}" stop
cp /tmp/sbc.conf.saved /usr/local/etc/sbc/sbc.conf

# The CI VM has no CARP peer; a VHID that is not on lo1 reads as "not
# master", which is what a backup sees. The failover itself is a lab check.
echo ">>> HA: a CARP backup stays stopped (I-HA-3, ADR-SBC-0023)"
echo "SBC_CARP='99@lo1'" >> /usr/local/etc/sbc/sbc.conf
"${SBC}" start > /tmp/sbc-ha.out 2>&1 || fail "sbc.sh start on a CARP backup failed: $(cat /tmp/sbc-ha.out)"
cat /tmp/sbc-ha.out
grep -q 'CARP backup here (99@lo1 missing)' /tmp/sbc-ha.out || fail "setup.sh did not say it is a CARP backup"
[ "$("${SBC}" status)" = "sbc is not running" ] || fail "started on a CARP backup"
grep -qx 'kamailio_enable="NO"' /etc/rc.conf.d/kamailio || fail "kamailio left enabled on a CARP backup"
"${SBC}" carp 99@lo1 || fail "sbc.sh carp on a CARP backup failed"
[ "$("${SBC}" status)" = "sbc is not running" ] || fail "the CARP action started the SBC on a backup"
cp /tmp/sbc.conf.saved /usr/local/etc/sbc/sbc.conf

echo ">>> Disabled: nothing starts"
sed -i '' 's/^SBC_ENABLED="1"/SBC_ENABLED="0"/' /usr/local/etc/sbc/sbc.conf
"${SBC}" start
STATUS="$("${SBC}" status)"
[ "${STATUS}" = "sbc is not running" ] || fail "started although disabled"
grep -qx 'kamailio_enable="NO"' /etc/rc.conf.d/kamailio || fail "kamailio left enabled"
grep -qx 'rtpproxy_carrier_enable="NO"' /etc/rc.conf.d/rtpproxy_carrier || fail "carrier media relay left enabled"

echo "service tests passed"
