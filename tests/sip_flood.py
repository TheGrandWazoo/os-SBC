#!/usr/bin/env python3
"""Send a burst of SIP OPTIONS over UDP from one address, without waiting.

Test S-1 (TST-SBC-0001, #103): a source that sends far more than the flood
limit must get banned, unless it is a trunk or on the remote-phone
allow-list. Standard library only, so it also runs from the lab SIP host.
Replies are not read: the CI checks the outcome afterwards with sip_probe.py.
Prints how many requests it sent.
"""

from __future__ import annotations

import argparse
import socket
import time
import uuid


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", required=True, help="the SBC's address")
    ap.add_argument("--port", type=int, default=5060)
    ap.add_argument("--bind", required=True, metavar="ADDR", help="source address")
    ap.add_argument("--rate", type=int, default=400, help="requests a second")
    ap.add_argument("--seconds", type=float, default=3.0, help="how long to send")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.bind, 0))
    local_port = sock.getsockname()[1]
    call_id = uuid.uuid4().hex
    total = int(args.rate * args.seconds)
    gap = 1.0 / args.rate
    start = time.monotonic()
    for seq in range(1, total + 1):
        msg = (
            f"OPTIONS sip:{args.host}:{args.port} SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP {args.bind}:{local_port};rport;branch=z9hG4bK{uuid.uuid4().hex[:16]}\r\n"
            "Max-Forwards: 70\r\n"
            f"From: <sip:flood@{args.bind}>;tag={call_id[:8]}\r\n"
            f"To: <sip:{args.host}>\r\n"
            f"Call-ID: {call_id}@{args.bind}\r\n"
            f"CSeq: {seq} OPTIONS\r\n"
            "User-Agent: os-sbc-ci-flood\r\n"
            "Content-Length: 0\r\n\r\n"
        )
        sock.sendto(msg.encode(), (args.host, args.port))
        # Keep the pace even, so the burst spans more than one pike unit.
        delay = start + seq * gap - time.monotonic()
        if delay > 0:
            time.sleep(delay)
    sock.close()
    print(f"sent {total} OPTIONS from {args.bind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
