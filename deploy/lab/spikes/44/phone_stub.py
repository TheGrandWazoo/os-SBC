#!/usr/bin/env python3
"""Spike #44 phone stub: answers qualify OPTIONS with 200 and INVITE with 486.

SIPp's -aa does not send its automatic 200 for OPTIONS before a call is up,
so the PBX's qualify could not be tested with SIPp alone. Standard library
only. Logs one line per request to stdout.

    python3 phone_stub.py 198.51.100.12 5070
"""

from __future__ import annotations

import socket
import sys
import time

COPY = ("via", "v", "from", "f", "to", "t", "call-id", "i", "cseq")


def reply(request: str, status: str, local: str) -> str:
    lines = request.split("\r\n")
    out = [f"SIP/2.0 {status}"]
    for line in lines[1:]:
        if not line:
            break
        name = line.split(":", 1)[0].strip().lower()
        if name in COPY:
            if name in ("to", "t") and ";tag=" not in line:
                line += ";tag=stub" + str(int(time.time()))
            out.append(line)
    out += [f"Contact: <sip:{local}>", "Content-Length: 0", "", ""]
    return "\r\n".join(out)


def main() -> int:
    addr, port = sys.argv[1], int(sys.argv[2])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((addr, port))
    local = f"{addr}:{port}"
    while True:
        data, peer = sock.recvfrom(65535)
        msg = data.decode(errors="replace")
        first = msg.split("\r\n", 1)[0]
        print(time.strftime("%H:%M:%S"), peer, first, flush=True)
        method = first.split(" ", 1)[0]
        if method == "OPTIONS":
            sock.sendto(reply(msg, "200 OK", local).encode(), peer)
        elif method == "INVITE":
            sock.sendto(reply(msg, "486 Busy Here", local).encode(), peer)
        elif method in ("BYE", "CANCEL"):
            sock.sendto(reply(msg, "200 OK", local).encode(), peer)


if __name__ == "__main__":
    sys.exit(main())
