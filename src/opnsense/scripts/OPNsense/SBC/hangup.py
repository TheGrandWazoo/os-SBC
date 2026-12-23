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
"""End every call cleanly before the SBC stops.

DES-SBC-0001 section 2.2 (#120, RES-SBC-0009). sbc.sh stop runs this while
Kamailio is still running, so a restart ends calls instead of leaving the
phone, the PBX and the carrier in a silent call. Answered calls get
dlg.end_dlg, which sends a BYE to both sides; ringing calls get tm.cancel,
which cancels the callee's branch and passes its 487 to the caller. Then it
waits up to 2 seconds for the calls to clear. It never fails the stop: if
Kamailio doesn't answer, it does nothing.

Only these JSON-RPC methods are sent. The values taken from a call are
checked first: h_entry, h_id and the CSeq must be numbers, and the Call-ID
printable text of at most 255 characters (THR-SBC-0018).
"""

from __future__ import annotations

import json
import os
import sys
import syslog
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live  # same directory; its rpc() talks to Kamailio

LIST = ("dlg.list", ())
ANSWERED = {3, 4}      # dlg.list states (RES-SBC-0006 F-3, F-4)
RINGING = {1, 2}       # dlg.end_dlg can't end these (RES-SBC-0009 F-9)
WAIT = 2.0             # seconds; every reply took under 13 ms in the lab (F-11)
POLL = 0.1
CALL_ID_MAX = 255


def log(line: str, priority: int) -> None:
    """One line to syslog as "os-sbc", on Kamailio's facility (local0)."""
    syslog.openlog("os-sbc", 0, syslog.LOG_LOCAL0)
    syslog.syslog(priority, line)
    syslog.closelog()


def number(value: object) -> int | None:
    """A non-negative integer, given as a number or as digits; else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 10:
        return int(value)
    return None


def call_id(value: object) -> str | None:
    """A Call-ID we are willing to send back: printable ASCII, no spaces."""
    if not isinstance(value, str) or not 0 < len(value) <= CALL_ID_MAX:
        return None
    if all(0x21 <= ord(ch) <= 0x7E for ch in value):
        return value
    return None


def plan(result: object) -> list[tuple[str, tuple]]:
    """dlg.list -> the JSON-RPC calls that end each answered or ringing call."""
    actions: list[tuple[str, tuple]] = []
    if not isinstance(result, list):
        return actions
    for dialog in result:
        if not isinstance(dialog, dict):
            continue
        state = number(dialog.get("state"))
        if state in ANSWERED:
            entry, ident = number(dialog.get("h_entry")), number(dialog.get("h_id"))
            if entry is not None and ident is not None:
                actions.append(("dlg.end_dlg", (entry, ident)))
        elif state in RINGING:
            caller = dialog.get("caller")
            cseq = number(caller.get("cseq")) if isinstance(caller, dict) else None
            cid = call_id(dialog.get("call-id"))
            if cid is not None and cseq is not None:
                # The CSeq number alone, as a string: "<n> INVITE" matches
                # nothing, and a number fails tm's "SS" scan (F-10).
                actions.append(("tm.cancel", (cid, str(cseq))))
        # Anything else (5: ending) is left alone (F-12).
    return actions


def calls_up(result: object) -> int:
    """Calls answered or ringing in a dlg.list result."""
    if not isinstance(result, list):
        return 0
    return sum(1 for d in result if isinstance(d, dict) and number(d.get("state")) in ANSWERED | RINGING)


def end_calls(rpc=None, sleep=time.sleep, clock=time.monotonic,
              wait: float = WAIT, poll: float = POLL) -> dict:
    """End the calls, wait for them to clear; report how many and what is left."""
    rpc = rpc or live.rpc
    try:
        result = rpc(*LIST, allowed={LIST})
    except live.Unavailable:
        return {"status": "ok", "ended": 0, "left": None}
    ended = 0
    for method, params in plan(result):
        try:
            # Exactly this call is allowed, with the values just checked.
            rpc(method, params, allowed={(method, params)})
            ended += 1
        except live.Unavailable as exc:
            if str(exc) == "no reply":
                break  # Kamailio is stuck: don't hold the stop up call by call
            # Otherwise the call ended meanwhile, or Kamailio refused it.
    left = calls_up(result) if ended == 0 else None
    deadline = clock() + wait
    while ended:
        try:
            left = calls_up(rpc(*LIST, allowed={LIST}))
        except live.Unavailable:
            left = None
            break
        if left == 0 or clock() >= deadline:
            break
        sleep(poll)
    if ended:
        line = f"os-sbc: ended {ended} call{'s' if ended != 1 else ''} before stopping the SBC"
        if left:
            line += f"; {left} still up"
        log(line, syslog.LOG_NOTICE)
    return {"status": "ok", "ended": ended, "left": left}


def main(argv: list[str] | None = None) -> int:
    print(json.dumps(end_calls()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
