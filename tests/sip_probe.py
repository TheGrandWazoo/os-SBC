#!/usr/bin/env python3
"""Send one SIP request over UDP and print the status line of the reply.

Used by the CI service test (I-SVC-1 smoke) and from the lab SIP host:
standard library only. The source address is the one the OS would use to
reach --host (127.0.0.1 for loopback targets), or --bind ADDR[:PORT].
Provisional (1xx) replies are skipped. Exit 0 if the final reply's status
code equals --expect, or if --expect none and nothing answers; 1 otherwise.
"""

from __future__ import annotations

import argparse
import ipaddress
import socket
import sys
import uuid


def source_address(host: str, port: int) -> str:
    """The local address the OS would send from to reach host:port."""
    if ipaddress.ip_address(socket.gethostbyname(host)).is_loopback:
        return "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((host, port))  # UDP connect sends nothing; it only picks a route
        return probe.getsockname()[0]


def parse_bind(value: str) -> tuple[str, int]:
    addr, _, port = value.partition(":")
    return addr, int(port) if port else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, default=5060)
    ap.add_argument("--method", default="OPTIONS")
    ap.add_argument("--uri-host", help="host in the request URI, if not --host")
    ap.add_argument("--expect", required=True, help="final status code, or 'none' for no reply")
    ap.add_argument("--bind", type=parse_bind, metavar="ADDR[:PORT]",
                    help="source address (and port); default: the route's source address")
    ap.add_argument("--timeout", type=float, default=5)
    args = ap.parse_args()

    bind = args.bind or (source_address(args.host, args.port), 0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(bind)
    sock.settimeout(args.timeout)
    laddr, lport = sock.getsockname()
    tag, call_id = uuid.uuid4().hex[:8], uuid.uuid4().hex
    target = args.uri_host or args.host
    uri = f"sip:{target}:{args.port}" if args.method == "OPTIONS" else f"sip:100@{target}:{args.port}"
    msg = (
        f"{args.method} {uri} SIP/2.0\r\n"
        f"Via: SIP/2.0/UDP {laddr}:{lport};branch=z9hG4bK{uuid.uuid4().hex[:10]};rport\r\n"
        f"Max-Forwards: 70\r\n"
        f"From: <sip:probe@{laddr}>;tag={tag}\r\n"
        f"To: <{uri}>\r\n"
        f"Call-ID: {call_id}\r\n"
        f"CSeq: 1 {args.method}\r\n"
        f"Contact: <sip:probe@{laddr}:{lport}>\r\n"
        f"Content-Length: 0\r\n\r\n"
    )
    sock.sendto(msg.encode(), (args.host, args.port))
    while True:
        try:
            reply = sock.recv(4096).decode(errors="replace")
        except TimeoutError:
            print(f"{args.method} -> no reply (sent from {laddr}:{lport})")
            return 0 if args.expect == "none" else 1
        status = reply.split("\r\n", 1)[0]
        code = status.split(" ")[1] if status.startswith("SIP/2.0 ") else ""
        if code.startswith("1") and not args.expect.startswith("1"):
            continue
        print(f"{args.method} -> {status}")
        return 0 if code == args.expect else 1


if __name__ == "__main__":
    sys.exit(main())
