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

# configd entry point for os-sbc: start | stop | restart | reload | status |
# carp [<vhid>@<device>]. Kamailio never starts on a configuration that fails
# `kamailio -c` (FR-SBC-SVC-0002).

SETUP=/usr/local/opnsense/scripts/OPNsense/SBC/setup.sh
CARP_SH=/usr/local/opnsense/scripts/OPNsense/SBC/carp.sh
CONF=/usr/local/etc/sbc/sbc.conf
CARP_LOCK=/var/run/sbc-carp.lock
HANGUP=/usr/local/opnsense/scripts/OPNsense/SBC/hangup.py
KAMAILIO_CFG=/usr/local/etc/kamailio/kamailio.cfg
RCD=/usr/local/etc/rc.d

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

sbc_start()
{
    if ! "${SETUP}"; then
        say err "setup failed; not starting (the reason is the line before)"
        return 1
    fi
    # The rc scripts started below run setup.sh again through their
    # ${name}_setup hooks. It has just run for this start, so they skip it:
    # one export, one certificate check and one log line per apply (#174).
    SBC_SETUP_DONE=1
    export SBC_SETUP_DONE

    # setup.sh marks the files it set up with *_sbc="YES"; on an HA pair the
    # *_enable lines stay NO so rc leaves the services off at boot, hence
    # onestart below (ADR-SBC-0023).
    # shellcheck source=/dev/null
    . /etc/rc.conf.d/kamailio
    if [ "${kamailio_sbc:-NO}" != "YES" ]; then
        echo "os-sbc: disabled, or CARP backup; nothing to start"
        return 0
    fi

    if ! CHECK="$(/usr/local/sbin/kamailio -c -f "${KAMAILIO_CFG}" 2>&1)"; then
        say err "Kamailio configuration check failed, not starting:"
        echo "${CHECK}" >&2
        # The check's own error lines, at most five, so the log says why.
        printf '%s\n' "${CHECK}" | grep -i 'error' | head -n 5 |
            while IFS= read -r line; do
                logger -t os-sbc -p local0.err "os-sbc: ${line}" 2>/dev/null || true
            done
        return 1
    fi

    "${RCD}/rtpproxy" onestart || return 1
    if carrier_relay; then
        "${RCD}/rtpproxy_carrier" onestart || return 1
    fi
    "${RCD}/kamailio" onestart
}

# Whether setup.sh enabled the carrier media relay (ADR-SBC-0020).
carrier_relay()
{
    # A file from before #108 has only the enable line (live.py reads both).
    grep -qxE 'rtpproxy_carrier_(sbc|enable)="YES"' /etc/rc.conf.d/rtpproxy_carrier 2>/dev/null
}

# Stop everything. "nohangup" skips ending the calls: on a CARP backup the
# VIPs have moved to the other node, so BYEs from here would go out from
# addresses this node no longer holds (ADR-SBC-0023 point 5).
sbc_stop()
{
    # End every call cleanly first, so a restart doesn't leave the phone, the
    # PBX and the carrier in a silent call (DES-SBC-0001 section 2.2, #120).
    # It waits at most about 2 seconds and never stops the stop.
    if [ "${1:-}" != "nohangup" ] && "${RCD}/kamailio" onestatus > /dev/null 2>&1; then
        "${HANGUP}" > /dev/null 2>&1 || true
    fi
    "${RCD}/kamailio" onestop 2>/dev/null
    "${RCD}/rtpproxy" onestop 2>/dev/null
    # Also when it is no longer enabled: a trunk's media networks may just
    # have been removed.
    "${RCD}/rtpproxy_carrier" onestop 2>/dev/null
    # Nothing runs, so nothing is stale (DES-SBC-0001 section 2.1).
    rm -f /var/run/sbc/running.sha256
    return 0
}

sbc_status()
{
    # The wording matters: OPNsense's service API looks for "is running".
    if "${RCD}/kamailio" onestatus > /dev/null 2>&1 &&
        "${RCD}/rtpproxy" onestatus > /dev/null 2>&1 &&
        { ! carrier_relay || "${RCD}/rtpproxy_carrier" onestatus > /dev/null 2>&1; }; then
        echo "sbc is running"
    else
        echo "sbc is not running"
    fi
}

# Whether any of the SBC's daemons is running.
sbc_any_running()
{
    for svc in kamailio rtpproxy rtpproxy_carrier; do
        if "${RCD}/${svc}" onestatus > /dev/null 2>&1; then
            return 0
        fi
    done
    return 1
}

load_conf()
{
    SBC_ENABLED=0
    SBC_CARP=""
    if [ -r "${CONF}" ]; then
        # shellcheck source=/dev/null
        . "${CONF}"
    fi
}

# A CARP event for VIP $1 (the hook, rc.syshook.d/carp/50-sbc), or none at
# the end of boot (rc.syshook.d/start/50-sbc). The event's own state is not
# used: events come one per VIP and can arrive out of order, so this looks
# at the state of all the SBC's VIPs now, and starts or stops to match
# (DES-SBC-0005 section 3). Idempotent; the caller holds CARP_LOCK.
sbc_carp()
{
    load_conf
    if [ -z "${SBC_CARP}" ] || [ "${SBC_ENABLED}" != "1" ]; then
        return 0
    fi
    if [ -n "${1:-}" ] && ! carp_ours "${1}"; then
        return 0
    fi
    if carp_master; then
        if "${RCD}/kamailio" onestatus > /dev/null 2>&1; then
            return 0
        fi
        # A sync from the master may have changed the settings without
        # rendering them here; render before starting on them.
        /usr/local/sbin/configctl template reload OPNsense/SBC > /dev/null 2>&1 ||
            say warning "could not render the SBC's files; starting on the ones on disk"
        say notice "CARP master for ${SBC_CARP}; starting the SBC here"
        sbc_start
    elif sbc_any_running; then
        say warning "no longer CARP master (${CARP_NOT_MASTER}); stopping the SBC here, calls up on it are lost"
        sbc_stop nohangup
    fi
}

case "${1:-}" in
carp)
    # One CARP change at a time: several VIPs change together on failover.
    # shellcheck source=carp.sh
    . "${CARP_SH}"
    shift
    if [ "${SBC_CARP_LOCKED:-}" != "1" ]; then
        SBC_CARP_LOCKED=1
        export SBC_CARP_LOCKED
        exec lockf -k -t 120 "${CARP_LOCK}" "$0" carp "$@"
    fi
    sbc_carp "${1:-}"
    ;;
start)
    sbc_start
    ;;
stop)
    sbc_stop
    ;;
restart | reload)
    sbc_stop
    sbc_start
    ;;
status)
    sbc_status
    ;;
*)
    echo "usage: $0 start|stop|restart|reload|status|carp [<vhid>@<device>]" >&2
    exit 1
    ;;
esac
