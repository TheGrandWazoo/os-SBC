#!/bin/sh
#
# Template tests T-CFG-1 and T-SVC-1 (TST-SBC-0001), run on FreeBSD after
# build-plugin.sh, which leaves opnsense/core in work/core and Kamailio
# installed (it is a package dependency).
#
# For each fixture config: render the OPNsense/SBC templates with OPNsense's
# own engine and check the result; for the enabled fixture, also run
# `kamailio -c` on the rendered configuration.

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
for EXPECT in 'SBC_ENABLED="1"' 'SBC_EXT_IF="vtnet0"' 'SBC_INT_IF="vtnet1"' \
    'SBC_SIP_PORT="5070"' 'SBC_RTP_MIN="30000"' 'SBC_RTP_MAX="31000"' \
    'SBC_EXT_ADV="203.0.113.10"'; do
    grep -qxF "${EXPECT}" "${E}" || fail "enabled sbc.conf lacks ${EXPECT}"
done
grep -qxF 'SBC_ENABLED="0"' "${OUT}/disabled/usr/local/etc/sbc/sbc.conf" ||
    fail "disabled sbc.conf is not SBC_ENABLED=\"0\""
K="${OUT}/enabled/usr/local/etc/kamailio/kamailio.cfg"
grep -q '^listen=udp:SBC_EXT_IP:5070 advertise SBC_EXT_ADV:5070$' "${K}" || fail "kamailio.cfg external listener"
grep -q '^alias=SBC_EXT_ADV:5070$' "${K}" || fail "kamailio.cfg alias for the advertised address"
grep -q '^listen=udp:SBC_INT_IP:5070$' "${K}" || fail "kamailio.cfg internal listener"
grep -q '^listen=tcp:SBC_EXT_IP:5070 advertise SBC_EXT_ADV:5070$' "${K}" || fail "kamailio.cfg external TCP listener"
grep -q '^listen=tcp:SBC_INT_IP:5070$' "${K}" || fail "kamailio.cfg internal TCP listener"
grep -q '^listen=udp:SBC_INT_IP:5080$' "${K}" || fail "kamailio.cfg PBX trunk-port listener"
grep -q 'force_send_socket(udp:SBC_INT_IP:5080);' "${K}" || fail "kamailio.cfg trunk calls not sent from the trunk port"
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

echo ">>> kamailio -c on the rendered configuration"
# Two local addresses stand in for the external and internal interfaces.
ifconfig lo0 alias 127.0.0.2/32 2>/dev/null || true
mkdir -p /usr/local/etc/kamailio
cat > /usr/local/etc/kamailio/sbc-local.cfg <<LOCAL
#!substdef "!SBC_EXT_IP!127.0.0.1!g"
#!substdef "!SBC_INT_IP!127.0.0.2!g"
#!substdef "!SBC_EXT_ADV!203.0.113.10!g"
LOCAL
kamailio -c -f "${K}"
echo "template tests passed"
