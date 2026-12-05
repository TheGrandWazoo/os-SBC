#!/bin/sh
#
# Service smoke test (I-SVC-1, I-SVC-2 in TST-SBC-0001), run on the FreeBSD
# build VM after check-templates.sh. Kamailio and rtpproxy are installed (they
# are package dependencies); our scripts are copied where the package puts them.
#
# Starts the SBC through sbc.sh on two loopback interfaces, with a root-owned
# /var/run/kamailio left in the way on purpose (found on the first real
# install, #23), sends real SIP requests, then stops it.

set -eu

SRC="$(pwd)"
SCRIPTS=/usr/local/opnsense/scripts/OPNsense/SBC
SBC="${SCRIPTS}/sbc.sh"
PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3)"

fail() {
    echo "FAILED: $*"
    tail -n 30 /var/log/messages 2>/dev/null || true
    "${SBC}" stop || true
    exit 1
}

echo ">>> Installing scripts and rendered configuration"
mkdir -p "${SCRIPTS}" /usr/local/etc/sbc /usr/local/etc/kamailio
cp "${SRC}"/src/opnsense/scripts/OPNsense/SBC/*.sh "${SCRIPTS}/"
chmod 755 "${SCRIPTS}"/*.sh
cp "${SRC}/work/render/enabled/usr/local/etc/kamailio/kamailio.cfg" /usr/local/etc/kamailio/kamailio.cfg
ifconfig lo1 create 2>/dev/null || true
ifconfig lo1 inet 127.0.0.3/32 up
cat > /usr/local/etc/sbc/sbc.conf <<CONF
SBC_ENABLED="1"
SBC_EXT_IF="lo0"
SBC_INT_IF="lo1"
SBC_EXT_ADV="203.0.113.10"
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
if sockstat -l -P udp | grep kamailio | grep -qE '\*:5070|0\.0\.0\.0:5070'; then
    fail "Kamailio listens on all addresses"
fi
sockstat -l -P udp | grep rtpproxy | grep -q '127.0.0.1:7722' || fail "rtpproxy control socket not on 127.0.0.1:7722"

echo ">>> SIP: OPTIONS answered, other requests refused"
"${PY}" "${SRC}/tests/sip_probe.py" --host 127.0.0.1 --port 5070 --method OPTIONS --expect 200 || fail "OPTIONS"
"${PY}" "${SRC}/tests/sip_probe.py" --host 127.0.0.3 --port 5070 --method OPTIONS --expect 200 || fail "OPTIONS on internal"
"${PY}" "${SRC}/tests/sip_probe.py" --host 127.0.0.1 --port 5070 --method INVITE --expect 503 || fail "INVITE"
"${PY}" "${SRC}/tests/sip_probe.py" --host 127.0.0.1 --uri-host 203.0.113.10 --port 5070 --method OPTIONS --expect 200 ||
    fail "OPTIONS to the advertised address not treated as local"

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

echo ">>> sbc.sh stop"
"${SBC}" stop
STATUS="$("${SBC}" status)"
echo "${STATUS}"
[ "${STATUS}" = "sbc is not running" ] || fail "status after stop: ${STATUS}"

echo ">>> Disabled: nothing starts"
sed -i '' 's/^SBC_ENABLED="1"/SBC_ENABLED="0"/' /usr/local/etc/sbc/sbc.conf
"${SBC}" start
STATUS="$("${SBC}" status)"
[ "${STATUS}" = "sbc is not running" ] || fail "started although disabled"
grep -qx 'kamailio_enable="NO"' /etc/rc.conf.d/kamailio || fail "kamailio left enabled"

echo "service tests passed"
