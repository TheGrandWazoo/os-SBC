#!/usr/bin/env python3
"""Spike #112: ask kamailio-spike112.cfg whether a rule matches a time.

Usage: tod_probe.py HOST[:PORT] CASES.tsv
Each line of CASES.tsv: label <TAB> rule|period:<string> <TAB> unix time or
ISO time in UTC (YYYY-MM-DDTHH:MM) or "now" <TAB> expected (match|nomatch|any).
Prints the verdict, the time as Kamailio's local zone reads it, and FAIL
where it differs from the expectation. Lab only.
"""

from __future__ import annotations

import calendar
import socket
import sys
import time
import uuid


def ask(host: str, port: int, header: str, value: str, when: str) -> tuple[str, str]:
    branch = "z9hG4bK" + uuid.uuid4().hex[:12]
    lines = [
        f"OPTIONS sip:spike@{host}:{port} SIP/2.0",
        "Via: SIP/2.0/UDP {via};rport;branch=" + branch,
        "Max-Forwards: 70",
        f"From: <sip:probe@{host}>;tag=1",
        f"To: <sip:spike@{host}>",
        f"Call-ID: {uuid.uuid4().hex}",
        "CSeq: 1 OPTIONS",
        f"{header}: {value}",
    ]
    if when != "now":
        lines.append(f"X-T: {when}")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((host, port))
        addr, sport = sock.getsockname()
        text = "\r\n".join(lines).replace("{via}", f"{addr}:{sport}")
        sock.send((text + "\r\nContent-Length: 0\r\n\r\n").encode())
        reply = sock.recv(65535).decode(errors="replace").split("\r\n")
    status = reply[0].split(" ", 2)[2] if reply[0].count(" ") >= 2 else reply[0]
    local = next((l.split(":", 1)[1].strip() for l in reply if l.lower().startswith("x-local:")), "")
    return status, local


def to_epoch(text: str) -> str:
    if text == "now" or text.isdigit():
        return text
    return str(calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M")))


def main() -> int:
    target, cases = sys.argv[1], sys.argv[2]
    host, _, port = target.partition(":")
    failed = 0
    with open(cases) as handle:
        lines = handle.readlines()
    for line in lines:
        if not line.strip() or line.startswith("#"):
            continue
        label, spec, when, expect = line.rstrip("\n").split("\t")
        header, value = ("X-Period", spec[7:]) if spec.startswith("period:") else ("X-Rule", spec)
        status, local = ask(host, int(port or 5099), header, value, to_epoch(when))
        bad = expect != "any" and status != expect
        failed += bad
        print(f"{'FAIL ' if bad else ''}{label:<34} {status:<8} {local}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
