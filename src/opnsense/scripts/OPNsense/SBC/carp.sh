#!/bin/sh

# Copyright (C) 2027 KSA Technologies, LLC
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

# CARP state of the SBC's virtual IPs (ADR-SBC-0023, DES-SBC-0005 section 2).
# Sourced by setup.sh and sbc.sh. OPNsense's lint wants every file here
# executable with a shebang; run on its own it only defines functions.
#
# SBC_CARP, from sbc.conf, lists the CARP VIPs among the SBC's addresses as
# "<vhid>@<device>", the form devd gives the CARP hook. Empty on a single
# firewall: there is no CARP check and the node always counts as master.

# The CARP state of one VIP ("MASTER", "BACKUP", "INIT"), from ifconfig's
# "carp: MASTER vhid 1 advbase 1 advskew 0" line; empty when the VHID is
# not on the device.
carp_state()
{
    carp_vhid="${1%%@*}"
    carp_dev="${1#*@}"
    ifconfig "${carp_dev}" 2>/dev/null |
        awk -v vhid="${carp_vhid}" '$1 == "carp:" && $3 == "vhid" && $4 == vhid { print $2; exit }'
}

# Succeeds when this node is master for every VIP in SBC_CARP. Otherwise it
# fails and sets CARP_NOT_MASTER to the first VIP that is not, with its
# state, for the log line.
carp_master()
{
    CARP_NOT_MASTER=""
    for carp_vip in ${SBC_CARP:-}; do
        carp_now="$(carp_state "${carp_vip}")"
        if [ "${carp_now}" != "MASTER" ]; then
            # shellcheck disable=SC2034 # read by setup.sh and sbc.sh
            CARP_NOT_MASTER="${carp_vip} ${carp_now:-missing}"
            return 1
        fi
    done
    return 0
}

# Whether a VIP, as devd names it ("<vhid>@<device>"), is one of the SBC's.
carp_ours()
{
    for carp_vip in ${SBC_CARP:-}; do
        [ "${carp_vip}" = "${1}" ] && return 0
    done
    return 1
}
