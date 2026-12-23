#!/usr/local/bin/python3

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

"""Turn the SBC's outbound kill switch on or off in the running Kamailio.

DES-SBC-0004 section 6 (FR-SBC-SEC-0014). configd runs this as
"sbc outbound on|off" after the API has saved the setting, so the switch
acts at once, without a restart, and the saved setting holds after one.
It sets the flag Kamailio checks for every outbound trunk call
(htable sbcctl, key outbound_block), reads it back, and logs one
"os-sbc ALERT kill-switch" line, which reaches the SBC log, Monit and
remote syslog like Kamailio's own alerts. It sends nothing else: the
JSON-RPC calls and their parameters are fixed here.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import syslog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live  # same directory; its rpc() talks to Kamailio

# A number, not text: jsonrpcs stores the text "1" as 0 (checked on Kamailio 6.0).
VALUES = {"on": 1, "off": 0}
ALLOWED = {("htable.seti", ("sbcctl", "outbound_block", v)) for v in VALUES.values()} | {
    ("htable.get", ("sbcctl", "outbound_block")),
}
MESSAGES = {
    "on": "outbound trunk calls are blocked, except emergency numbers",
    "off": "outbound trunk calls are allowed again",
}


def log(line: str, priority: int) -> None:
    """One line to syslog as "os-sbc", on Kamailio's facility (local0)."""
    syslog.openlog("os-sbc", 0, syslog.LOG_LOCAL0)
    syslog.syslog(priority, line)
    syslog.closelog()


def apply(state: str) -> dict:
    """Set the flag in Kamailio; report whether it now holds that value."""
    value = VALUES[state]
    try:
        live.rpc("htable.seti", ("sbcctl", "outbound_block", value), allowed=ALLOWED)
        now = live.parse_block(live.rpc("htable.get", ("sbcctl", "outbound_block"), allowed=ALLOWED))
    except live.Unavailable:
        now = None
    applied = now == (state == "on")
    if applied:
        log(f"os-sbc ALERT kill-switch: {state}, {MESSAGES[state]}", syslog.LOG_ALERT)
    else:
        # Kamailio is stopped (it starts with the saved setting) or did not
        # take the value: say so, still as an alert, as the admin asked for it.
        log(f"os-sbc ALERT kill-switch: {state} saved, not applied to a running Kamailio;"
            f" it takes effect when the SBC starts", syslog.LOG_ALERT)
    return {"status": "ok", "outbound_block": state, "applied": applied}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("state", choices=sorted(VALUES))
    args = ap.parse_args(argv)
    print(json.dumps(apply(args.state)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
