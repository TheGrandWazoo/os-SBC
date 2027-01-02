#!/bin/sh

# Copyright (C) 2026 KSA Technologies, LLC
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
# AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
# OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

# Prepare Kamailio and rtpproxy to start (DES-SBC-0001 section 2).
#
# Runs before every start: from sbc.sh (configd), and at boot through
# rc.subr's ${name}_setup hook, which this script itself writes into
# /etc/rc.conf.d. Interface addresses are resolved here, at start, because
# WAN addresses can change (DHCP, PPPoE).
#
# Reads /usr/local/etc/sbc/sbc.conf (generated from the OPNsense model).
# Writes /usr/local/etc/kamailio/sbc-local.cfg, the TLS files through tls.py
# (ADR-SBC-0021), and
# /etc/rc.conf.d/{kamailio,rtpproxy,rtpproxy_carrier}.
#
# On an HA pair (SBC_CARP set, ADR-SBC-0023) it refuses to set up on a node
# that is not CARP master for all of the SBC's VIPs, and the rc.conf.d files
# leave the services off at boot: the CARP hooks start them on the master.

set -eu

# sbc.sh has already run this for the start in progress, and the rc script
# calling it now is one sbc.sh started (#174). At boot, and for a service
# started on its own, the variable is unset and setup runs as usual.
if [ "${SBC_SETUP_DONE:-}" = "1" ]; then
    exit 0
fi

SELF=/usr/local/opnsense/scripts/OPNsense/SBC/setup.sh
CONF=/usr/local/etc/sbc/sbc.conf
LOCAL=/usr/local/etc/kamailio/sbc-local.cfg
RCCONF=/etc/rc.conf.d

# One line for whoever ran this script, on stderr, and the same line in the
# SBC log (syslog "os-sbc" on local0, as the Python helpers log). configd
# drops a script action's output, so a line on stderr alone reaches no one
# (#185). LEVEL is a syslog level: err for a refusal, warning for a notice.
say()
{
    say_level="$1"
    shift
    echo "os-sbc: $*" >&2
    logger -t os-sbc -p "local0.${say_level}" "os-sbc: $*" 2>/dev/null || true
}

disable()
{
    echo 'kamailio_enable="NO"' > "${RCCONF}/kamailio"
    echo 'rtpproxy_enable="NO"' > "${RCCONF}/rtpproxy"
    echo 'rtpproxy_carrier_enable="NO"' > "${RCCONF}/rtpproxy_carrier"
}

if [ ! -r "${CONF}" ]; then
    say err "${CONF} missing; apply the settings under Services > SBC"
    disable
    exit 1
fi

SBC_ENABLED=0
SBC_EXT_ADV=""
SBC_CARRIER_RELAY=0
SBC_CARRIER_IP=""
SBC_TRUNKS=0
SBC_TLS=0
SBC_EXT_VIP=""
SBC_INT_VIP=""
SBC_CARP=""
# shellcheck source=/dev/null
. "${CONF}"

if [ "${SBC_ENABLED}" != "1" ]; then
    disable
    exit 0
fi

# The template already checks and quotes every value; check again before
# they go into sbc-local.cfg and rc.conf.d (NFR-SBC-0007, DES-SBC-0001 2).
is_port()
{
    case "${1}" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "${1}" -ge 1 ] && [ "${1}" -le 65535 ]
}

is_ipv4()
{
    case "${1}" in
        *[!0-9.]*|.*|*.|*..*) return 1 ;;
    esac
    [ "$(echo "${1}" | tr -cd . | wc -c | tr -d ' ')" -eq 3 ]
}

if ! is_port "${SBC_RTP_MIN:-}" || ! is_port "${SBC_RTP_MAX:-}"; then
    say err "invalid media port range in ${CONF}; not starting"
    disable
    exit 1
fi
if [ "${SBC_CARRIER_RELAY}" = "1" ] &&
    { ! is_port "${SBC_CARRIER_RTP_MIN:-}" || ! is_port "${SBC_CARRIER_RTP_MAX:-}"; }; then
    say err "invalid carrier media port range in ${CONF}; not starting"
    disable
    exit 1
fi
if [ -n "${SBC_EXT_ADV}" ] && ! is_ipv4 "${SBC_EXT_ADV}"; then
    say err "invalid advertised address in ${CONF}; not starting"
    disable
    exit 1
fi
if [ -n "${SBC_CARRIER_IP}" ] && ! is_ipv4 "${SBC_CARRIER_IP}"; then
    say err "invalid carrier LAN address in ${CONF}; not starting"
    disable
    exit 1
fi
if { [ -n "${SBC_EXT_VIP}" ] && ! is_ipv4 "${SBC_EXT_VIP}"; } ||
    { [ -n "${SBC_INT_VIP}" ] && ! is_ipv4 "${SBC_INT_VIP}"; }; then
    say err "invalid external or LAN address in ${CONF}; not starting"
    disable
    exit 1
fi
# Each entry is "<vhid>@<device>"; grep -v finds one that is not.
# shellcheck disable=SC2086
if [ -n "${SBC_CARP}" ] &&
    printf '%s\n' ${SBC_CARP} | grep -Evqx '[0-9]{1,3}@[A-Za-z0-9_.]{1,32}'; then
    say err "invalid CARP VIP list in ${CONF}; not starting"
    disable
    exit 1
fi

# HA (ADR-SBC-0023 point 4): only the node that is CARP master for every one
# of the SBC's VIPs runs it. A backup stays stopped, which is not an error:
# boot, Apply and a sync from the master all end here on a backup.
# shellcheck source=carp.sh
. "$(dirname "${SELF}")/carp.sh"
if ! carp_master; then
    say warning "CARP backup here (${CARP_NOT_MASTER}); the SBC runs on the CARP master only and stays stopped on this firewall"
    disable
    exit 0
fi

# First IPv4 address of an interface (IPv6 is on the roadmap), other than
# the address given as the second argument: the carrier LAN address is a
# virtual IP on the internal interface, never its main address.
ipv4()
{
    ifconfig "${1}" inet 2>/dev/null |
        awk -v skip="${2:-}" '$1 == "inet" && $2 != skip { print $2; exit }'
}

# Whether an IPv4 address is configured on an interface.
has_ipv4()
{
    ifconfig "${1}" inet 2>/dev/null | awk -v want="${2}" '$1 == "inet" && $2 == want { found = 1 } END { exit !found }'
}

# A chosen external or LAN address (an HA pair's CARP VIPs) is used as it
# is, once it is on its interface; otherwise the interface's own address.
require_on()
{
    if [ -n "${2}" ] && ! has_ipv4 "${1}" "${2}"; then
        say err "${3} address ${2} is not on ${1}; add it under Interfaces > Virtual IPs; not starting"
        disable
        exit 1
    fi
}
require_on "${SBC_EXT_IF}" "${SBC_EXT_VIP}" external
require_on "${SBC_INT_IF}" "${SBC_INT_VIP}" LAN
EXT_IP="${SBC_EXT_VIP:-$(ipv4 "${SBC_EXT_IF}")}"
INT_IP="${SBC_INT_VIP:-$(ipv4 "${SBC_INT_IF}" "${SBC_CARRIER_IP}")}"

if [ -z "${EXT_IP}" ] || [ -z "${INT_IP}" ]; then
    say err "no IPv4 address on ${SBC_EXT_IF} (external) or ${SBC_INT_IF} (internal); not starting"
    disable
    exit 1
fi

# The carrier LAN address (ADR-SBC-0022): Kamailio listens on it, so it must
# be on the internal interface, or Kamailio would not start. Without it,
# kamailio.cfg sets up no trunk and refuses carrier calls; phones still work.
if [ -n "${SBC_CARRIER_IP}" ] && ! has_ipv4 "${SBC_INT_IF}" "${SBC_CARRIER_IP}"; then
    say err "carrier LAN address ${SBC_CARRIER_IP} is not on ${SBC_INT_IF} (internal); add it under Interfaces > Virtual IPs; not starting"
    disable
    exit 1
fi
if [ "${SBC_TRUNKS}" = "1" ] && [ -z "${SBC_CARRIER_IP}" ]; then
    say warning "trunks are enabled but no carrier LAN address is set; carrier calls are refused until it is set under Services > SBC > Settings"
fi

# Kamailio runs as kamailio:kamailio and keeps its pid file and control
# socket in /var/run/kamailio. Its rc script only creates that directory when
# it is missing, so one left behind by root stops Kamailio from starting.
install -d -o kamailio -g kamailio -m 0750 /var/run/kamailio
chown kamailio:kamailio /var/run/kamailio
chmod 0750 /var/run/kamailio

# The destination-policy files (DES-SBC-0004) are written by configd as
# root:wheel 0640 in a 0750 directory, which Kamailio, running as kamailio,
# cannot read; it then refuses to start. Let the kamailio group read them,
# and nobody else.
POLICY=/usr/local/etc/kamailio/sbc-policy
if [ -d "${POLICY}" ]; then
    chown -R root:kamailio "${POLICY}"
    chmod 0750 "${POLICY}"
    find "${POLICY}" -type f -exec chmod 0640 {} +
fi
# The same for the trunk-health list (ADR-SBC-0024), which dispatcher
# reads at start and on a reload.
DSLIST=/usr/local/etc/kamailio/dispatcher.list
if [ -f "${DSLIST}" ]; then
    chown root:kamailio "${DSLIST}"
    chmod 0640 "${DSLIST}"
fi

# Behind another NAT the public address differs from the interface's own
# (FR-SBC-NET-0002); otherwise advertise the interface address itself.
EXT_ADV="${SBC_EXT_ADV:-${EXT_IP}}"

# SIP over TLS (ADR-SBC-0021 D-4): tls.py exports and checks the
# certificate and prints the defines that turn the listener on. A failed
# check prints nothing and logs why, so the SBC starts on plain SIP alone.
# With TLS off it removes tls.cfg. Only the two known lines are accepted.
TLS_OUT="$("$(dirname "${SELF}")/tls.py" setup)" ||
    say warning "TLS setup failed; TLS listener off, plain SIP still up"
TLS_DEFINES=""
if [ "${SBC_TLS}" = "1" ] && printf '%s\n' "${TLS_OUT}" | grep -qx '#!define SBC_TLS'; then
    TLS_DEFINES="#!define SBC_TLS"
    if printf '%s\n' "${TLS_OUT}" | grep -qx '#!define SBC_TLS_NAMECHECK'; then
        TLS_DEFINES="${TLS_DEFINES}
#!define SBC_TLS_NAMECHECK"
    fi
fi

umask 022
mkdir -p "$(dirname "${LOCAL}")"
cat > "${LOCAL}.new" <<EOF
# Generated by os-sbc setup.sh at $(date -u +%Y-%m-%dT%H:%M:%SZ); do not edit.
# Addresses of the interfaces chosen under Services > SBC, resolved at start.
#!substdef "!SBC_EXT_IP!${EXT_IP}!g"
#!substdef "!SBC_INT_IP!${INT_IP}!g"
#!substdef "!SBC_EXT_ADV!${EXT_ADV}!g"
${TLS_DEFINES}
EOF
mv "${LOCAL}.new" "${LOCAL}"

# rc starts the services at boot on a single firewall. On an HA pair it
# must not: the node may come up as backup, and rc starts a service even
# when its setup hook refuses. sbc.sh starts them with onestart either way,
# and reads the *_sbc="YES" lines to know they are set up.
BOOT=YES
if [ -n "${SBC_CARP}" ]; then
    BOOT=NO
fi

cat > "${RCCONF}/kamailio" <<EOF
kamailio_enable="${BOOT}"
kamailio_sbc="YES"
kamailio_setup="${SELF}"
kamailio_flags="-u kamailio -g kamailio"
EOF

# Bridge mode: internal (LAN) address first, external (WAN) second, so
# Kamailio's direction flags i/e map to LAN/WAN (DES-SBC-0001 section 5).
# The control socket is reachable from this host only.
cat > "${RCCONF}/rtpproxy" <<EOF
rtpproxy_enable="${BOOT}"
rtpproxy_sbc="YES"
rtpproxy_setup="${SELF}"
rtpproxy_ctrl_socket="udp:127.0.0.1:7722"
rtpproxy_laddr="${INT_IP}/${EXT_IP}"
rtpproxy_paddr="${INT_IP}/${EXT_ADV}"
rtpproxy_flags="-m ${SBC_RTP_MIN} -M ${SBC_RTP_MAX}"
EOF

# The carrier media relay (ADR-SBC-0020): the same layout on its own range
# and control socket, only when a trunk lists media networks. Kamailio's
# relay set 1 points at it.
if [ "${SBC_CARRIER_RELAY}" = "1" ]; then
    cat > "${RCCONF}/rtpproxy_carrier" <<EOF
rtpproxy_carrier_enable="${BOOT}"
rtpproxy_carrier_sbc="YES"
rtpproxy_carrier_ctrl_socket="udp:127.0.0.1:7723"
rtpproxy_carrier_laddr="${INT_IP}/${EXT_IP}"
rtpproxy_carrier_paddr="${INT_IP}/${EXT_ADV}"
rtpproxy_carrier_flags="-m ${SBC_CARRIER_RTP_MIN} -M ${SBC_CARRIER_RTP_MAX}"
EOF
else
    echo 'rtpproxy_carrier_enable="NO"' > "${RCCONF}/rtpproxy_carrier"
fi

# What Kamailio and rtpproxy are about to load, so the pages can tell when
# the running SBC is older than the files on disk, after an upgrade
# (ADR-SBC-0016, DES-SBC-0001 section 2.1). A failure here must not stop
# the SBC from starting: the pages then show it as stale.
"$(dirname "${SELF}")/restart.py" record ||
    say warning "could not record the running configuration; the pages may ask for a restart"

# Printed once per start (#174, I-SVC-7), and logged as the start's marker.
SUMMARY="external ${SBC_EXT_IF} ${EXT_IP} (advertised ${EXT_ADV}), internal ${SBC_INT_IF} ${INT_IP}${SBC_CARRIER_IP:+, carrier ${SBC_CARRIER_IP}}${SBC_CARP:+, CARP master for ${SBC_CARP}}"
echo "os-sbc: ${SUMMARY}"
logger -t os-sbc -p local0.notice "os-sbc: ${SUMMARY}" 2>/dev/null || true
