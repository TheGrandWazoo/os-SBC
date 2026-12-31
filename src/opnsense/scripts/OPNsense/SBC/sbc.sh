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

# configd entry point for os-sbc: start | stop | restart | reload | status.
# Kamailio never starts on a configuration that fails `kamailio -c`
# (FR-SBC-SVC-0002).

SETUP=/usr/local/opnsense/scripts/OPNsense/SBC/setup.sh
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

    # shellcheck source=/dev/null
    . /etc/rc.conf.d/kamailio
    if [ "${kamailio_enable:-NO}" != "YES" ]; then
        echo "os-sbc: disabled; nothing to start"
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

    "${RCD}/rtpproxy" start || return 1
    if carrier_relay; then
        "${RCD}/rtpproxy_carrier" start || return 1
    fi
    "${RCD}/kamailio" start
}

# Whether setup.sh enabled the carrier media relay (ADR-SBC-0020).
carrier_relay()
{
    grep -qx 'rtpproxy_carrier_enable="YES"' /etc/rc.conf.d/rtpproxy_carrier 2>/dev/null
}

sbc_stop()
{
    # End every call cleanly first, so a restart doesn't leave the phone, the
    # PBX and the carrier in a silent call (DES-SBC-0001 section 2.2, #120).
    # It waits at most about 2 seconds and never stops the stop.
    if "${RCD}/kamailio" onestatus > /dev/null 2>&1; then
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

case "${1:-}" in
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
    echo "usage: $0 start|stop|restart|reload|status" >&2
    exit 1
    ;;
esac
