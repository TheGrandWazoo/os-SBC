#!/bin/sh
#
# Toll-fraud calls against a running SBC (DES-SBC-0004; CI part of I-SEC-5,
# I-SEC-6, I-SEC-7 and I-SEC-10 in TST-SBC-0001). Run by check-service.sh,
# or by hand against any Kamailio rendered from tests/fixtures/config/enabled.xml
# with sip_responder.py standing in for the PBX and the carrier:
#
#   SBC_LAN=127.0.0.3 SBC_WAN=127.0.0.1 SBC_PORT=5070 PBX=192.0.2.20 \
#   TRUNK=198.51.100.5 BAN_SOURCES="198.51.100.80 198.51.100.81" \
#   ALERT_LOG=/var/log/messages tests/check_fraud.sh
#
# The fixture's trunk A allows 2 concurrent calls and 8 an hour, warns at
# 50%, allows +44 and +1268555, and denies +4420 and +12125550199; bans come
# after 3 failures, ban-burst at 2 bans, auth-burst at 6 failures.
# ALERT_LOG, when set, is a file Kamailio's log lines reach: the alert
# lines are checked there. BAN_SOURCES are two local addresses the probe
# can send from that nothing else uses.
#
# Every call here is new to Kamailio, which must have started fresh: the
# hourly count starts at zero.

set -eu

: "${SBC_LAN:?}" "${SBC_WAN:?}" "${SBC_PORT:?}" "${PBX:?}" "${TRUNK:?}" "${BAN_SOURCES:?}"
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3)"

fail() { echo "FAILED: $*"; exit 1; }
probe() { "${PY}" "${HERE}/sip_probe.py" "$@"; }

# A request from the PBX to trunk A for NUMBER; prints the probe's line.
out() {
    METHOD="$1"; NUMBER="$2"; EXPECT="$3"; shift 3
    probe --host "${SBC_LAN}" --port "${SBC_PORT}" --bind "${PBX}" --method "${METHOD}" \
        --uri "sip:${NUMBER}@${TRUNK}:5060" --expect "${EXPECT}" "$@" ||
        fail "${METHOD} to ${NUMBER}: expected ${EXPECT}"
}

echo ">>> Destination policy (I-SEC-6, T-FRAUD-1 cases on a running Kamailio)"
# Passed calls reach the stand-in carrier, which answers 486.
out INVITE 2125551234 486                 # domestic, 10 digits (count 1)
out INVITE +447700900123 486              # allowed prefix +44 (2)
out INVITE 011447700900123 486            # 011 form of the same (3)
out INVITE 447700900123 486               # bare country code and number (4)
out INVITE 1-268-555-0100 486             # allowed +1268555 inside a Caribbean code, separators (5)
out INVITE 911 486                        # emergency: not counted
out INVITE 1911 486                       # #150: 1 in front is the same call
out INVITE +1-911 486                     # and +1, with a separator
# Toll-free. The carrier challenges this one (401): it is taken off the
# hourly count again, as the PBX's retry with credentials is the same call.
out INVITE 18005550100 401 --header 'Authorization: Digest username="pbx", realm="ci", nonce="n1", uri="sip:x", response="x"'
out INVITE +442071234567 403              # +4420 denied, longer than the allowed +44
out INVITE 18765550100 403                # Caribbean (international)
out INVITE +33123456789 403               # international, not allowed
out INVITE 19005551234 403                # premium 900
out INVITE 12129761234 403                # premium 976 exchange
out INVITE 15215550100 403                # premium 5XX personal number
out INVITE 12125550199 403                # single number denied
out INVITE 9115551234 403                 # 911 by prefix is not an emergency call
out INVITE 19115551234 403                # nor with 1 in front (N11 area code)
out INVITE 411 403                        # service number
out INVITE '*6701144123456789' 403        # caller-ID prefix: not a plain number
out INVITE '%2B447700900123' 403          # escaped +
out INVITE 1212555123x 403                # not a plain number
out INVITE 12115551234 403                # N11 area code: unknown
out INVITE 18765550101 403 --from-user 'x%20os-sbc%20ALERT%0a'  # a From user that tries to forge a line
out MESSAGE 18765550100 403               # MESSAGE is checked too
out MESSAGE 2125551234 200                # and passes when allowed, without counting
probe --host "${SBC_LAN}" --port "${SBC_PORT}" --bind "${PBX}" --method INVITE \
    --uri "sip:${TRUNK}:5060" --expect 403 || fail "INVITE without a user part"
probe --host "${SBC_LAN}" --port "${SBC_PORT}" --bind "${PBX}" --method OPTIONS \
    --uri "sip:${TRUNK}:5060" --expect 200 || fail "OPTIONS to the trunk is not checked"

echo ">>> Concurrent limit (I-SEC-5): 2 calls ringing, the third refused"
# "ring" makes the stand-in carrier ring for 4 seconds, then answer 486.
out INVITE 2125551001 180  --to "sip:ring@${TRUNK}"       # (6)
out INVITE 2125551002 180  --to "sip:ring@${TRUNK}"       # (7)
out INVITE 2125551003 503
sleep 6
echo ">>> Hourly limit (I-SEC-5): 8 calls in the hour, the ninth refused"
out INVITE 2125551004 486                 # (8)
out INVITE 2125551005 503
out INVITE 933 486                        # emergency numbers skip the limits

echo ">>> Calls the carrier would place for us (I-SEC-10)"
probe --host "${SBC_LAN}" --port "${SBC_PORT}" --bind "${PBX}" --method REFER \
    --uri "sip:carrier@${TRUNK}:5060" --to-tag t1 --header "Route: <sip:${SBC_LAN}:${SBC_PORT};lr>" \
    --header "Refer-To: <sip:18765550100@${TRUNK}>" --expect 403 || fail "REFER towards the trunk not refused"
probe --host "${SBC_WAN}" --port "${SBC_PORT}" --bind "${TRUNK}" --method INVITE \
    --to "sip:redirect@${SBC_WAN}" --expect 480 || fail "the PBX's 302 to a carrier call did not become 480"

echo ">>> Ban and authentication bursts (I-SEC-7)"
AUTHZ='Authorization: Digest username="1001", realm="ci", nonce="n1", uri="sip:x", response="bad"'
for SRC in ${BAN_SOURCES}; do
    for I in 1 2 3; do
        probe --host "${SBC_WAN}" --port "${SBC_PORT}" --method REGISTER --bind "${SRC}" \
            --header "${AUTHZ}" --expect 401 || fail "wrong password ${I} from ${SRC}"
    done
    probe --host "${SBC_WAN}" --port "${SBC_PORT}" --method OPTIONS --bind "${SRC}" \
        --expect none --timeout 2 || fail "${SRC} was not banned"
done

if [ -n "${ALERT_LOG:-}" ]; then
    echo ">>> Alert lines (T-FRAUD-3 on a running Kamailio)"
    sleep 1
    grep -o 'os-sbc.*' "${ALERT_LOG}" | grep -E 'ALERT|alert already sent' || true
    one() {
        N="$(grep -c "os-sbc ALERT $1:" "${ALERT_LOG}" || true)"
        [ "${N}" -eq 1 ] || fail "expected one 'os-sbc ALERT $1' line, found ${N}"
    }
    for KIND in destination-denied limit-concurrent limit-hourly outbound-warning \
        refer-refused redirect-refused ban-burst auth-burst; do
        one "${KIND}"
    done
    grep -q "os-sbc ALERT destination-denied: trunk ${TRUNK}, INVITE to +442071234567, class international, from probe" "${ALERT_LOG}" ||
        fail "the first destination-denied alert does not name trunk, number, class and caller"
    grep -q 'os-sbc: destination-denied, alert already sent in the last 5 minutes: .* to +18765550100, class international' "${ALERT_LOG}" ||
        fail "a repeat refusal was not logged without ALERT"
    grep -q 'os-sbc ALERT limit-concurrent: trunk .*, concurrent calls 2, limit 2$' "${ALERT_LOG}" || fail "limit-concurrent details"
    grep -q 'os-sbc ALERT limit-hourly: trunk .*, calls in the last hour 8, limit 8$' "${ALERT_LOG}" || fail "limit-hourly details"
    grep -q 'os-sbc ALERT outbound-warning: trunk .*, concurrent calls 1, limit 2$' "${ALERT_LOG}" || fail "outbound-warning details"
    grep -q 'os-sbc ALERT ban-burst: 2 addresses banned in 10 minutes$' "${ALERT_LOG}" || fail "ban-burst details"
    grep -q 'os-sbc ALERT auth-burst: 6 authentication failures in 10 minutes from [0-9]* addresses$' "${ALERT_LOG}" ||
        fail "auth-burst details"
    grep -q 'os-sbc: destination-denied, .* to +18765550101, class international, from x20os-sbc20ALERT0a$' "${ALERT_LOG}" ||
        fail "the From user was not cleaned"
    # #150: every emergency call alerts, each with its own line.
    for NUM in 911 1911 +1911 933; do
        grep -q "os-sbc ALERT emergency-call: trunk ${TRUNK}, call to ${NUM} from probe\$" "${ALERT_LOG}" ||
            fail "no emergency-call alert for ${NUM}"
    done
    grep -q 'os-sbc ALERT redirect-refused: trunk .*, the PBX.s redirect to +18765550100 replaced with 480' "${ALERT_LOG}" ||
        fail "redirect-refused details"
    if grep 'os-sbc' "${ALERT_LOG}" | grep -q '6701144\|%2B\|1212555123x'; then
        fail "an alert carries the number as dialled instead of only digits"
    fi
fi
echo "toll-fraud checks passed"
