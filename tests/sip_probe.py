#!/usr/bin/env python3
"""Send one SIP request over UDP and print the status line of the reply.

Used by the CI service test (I-SVC-1 smoke) and from the lab SIP host:
standard library only. The source address is the one the OS would use to
reach --host (127.0.0.1 for loopback targets), or --bind ADDR[:PORT].
--contact replaces the default Contact (repeat it for several headers;
'*' is allowed), --header adds any other header (repeatable), --show prints
the named reply headers, --tcp sends over TCP, --to-tag makes the request
look like one inside a dialog, --to and --from-user set those headers. Provisional (1xx) replies are skipped. Exit 0 if the final reply's status
code equals --expect, or if --expect none and nothing answers; 1 otherwise.
--ack-route ROUTE (UDP, INVITE) then ACKs a negative final reply with that
Route header, as a phone with an outbound proxy does, and fails if the ACK
is answered or the final reply is retransmitted within --ack-wait seconds
(#122).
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
    ap.add_argument("--uri", help="the whole request URI (overrides --uri-host)")
    ap.add_argument("--expect", required=True, help="final status code, or 'none' for no reply")
    ap.add_argument("--bind", type=parse_bind, metavar="ADDR[:PORT]",
                    help="source address (and port); default: the route's source address")
    ap.add_argument("--timeout", type=float, default=5)
    ap.add_argument("--contact", action="append", metavar="VALUE",
                    help="Contact header value; repeat for several; default: the probe's own")
    ap.add_argument("--header", action="append", default=[], metavar="'NAME: VALUE'",
                    help="extra request header, such as Authorization; repeatable")
    ap.add_argument("--show", action="append", default=[], metavar="HEADER",
                    help="print this header from the final reply; repeatable")
    ap.add_argument("--tcp", action="store_true", help="send over TCP instead of UDP")
    ap.add_argument("--to-tag", help="To tag, for a request inside a dialog")
    ap.add_argument("--to", help="To URI, if not the request URI")
    ap.add_argument("--from-user", default="probe", help="user part of the From URI")
    ap.add_argument("--ack-route", metavar="ROUTE",
                    help="ACK a negative final reply with this Route header (UDP INVITE only)")
    ap.add_argument("--ack-wait", type=float, default=3.0,
                    help="seconds to watch for retransmissions after the ACK")
    args = ap.parse_args()

    bind = args.bind or (source_address(args.host, args.port), 0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM if args.tcp else socket.SOCK_DGRAM)
    sock.bind(bind)
    sock.settimeout(args.timeout)
    laddr, lport = sock.getsockname()
    transport = "TCP" if args.tcp else "UDP"
    tag, call_id = uuid.uuid4().hex[:8], uuid.uuid4().hex
    target = args.uri_host or args.host
    uri = f"sip:{target}:{args.port}" if args.method == "OPTIONS" else f"sip:100@{target}:{args.port}"
    uri = args.uri or uri
    contacts = args.contact or [f"<sip:probe@{laddr}:{lport}>"]
    via = f"Via: SIP/2.0/{transport} {laddr}:{lport};branch=z9hG4bK{uuid.uuid4().hex[:10]};rport\r\n"
    msg = (
        f"{args.method} {uri} SIP/2.0\r\n"
        + via
        + f"Max-Forwards: 70\r\n"
        f"From: <sip:{args.from_user}@{laddr}>;tag={tag}\r\n"
        f"To: <{args.to or uri}>{';tag=' + args.to_tag if args.to_tag else ''}\r\n"
        f"Call-ID: {call_id}\r\n"
        f"CSeq: 1 {args.method}\r\n"
        + "".join(f"Contact: {c}\r\n" for c in contacts)
        + "".join(f"{h}\r\n" for h in args.header)
        + "Content-Length: 0\r\n\r\n"
    )
    if args.tcp:
        sock.connect((args.host, args.port))
        sock.sendall(msg.encode())
    else:
        sock.sendto(msg.encode(), (args.host, args.port))
    pending: list[str] = []
    while True:
        try:
            if not pending:
                data = sock.recv(65535).decode(errors="replace")
                if not data:
                    raise TimeoutError
                # A TCP read may hold several replies; ours carry no body.
                pending = [m for m in data.split("\r\n\r\n") if m.strip()] if args.tcp else [data]
            reply = pending.pop(0)
        except TimeoutError:
            print(f"{args.method} -> no reply (sent from {laddr}:{lport})")
            return 0 if args.expect == "none" else 1
        status = reply.split("\r\n", 1)[0]
        code = status.split(" ")[1] if status.startswith("SIP/2.0 ") else ""
        if code.startswith("1") and code != args.expect:
            continue
        print(f"{args.method} -> {status}")
        wanted = {h.lower() for h in args.show}
        for line in reply.split("\r\n")[1:]:
            if not line:
                break
            if line.split(":", 1)[0].strip().lower() in wanted:
                print(line)
        if code != args.expect:
            return 1
        if args.ack_route and not args.tcp and args.method == "INVITE" and code >= "300":
            return send_ack(sock, args, uri, via, tag, call_id, reply)
        return 0


def send_ack(sock, args, uri, via, tag, call_id, reply) -> int:
    """ACK a negative final reply hop by hop, with a preloaded Route (#122).

    The ACK uses the INVITE's Via branch and the reply's To header, as
    RFC 3261 section 17.1.1.3 says. Then nothing should come back: no reply
    to the ACK, and no retransmission of the final reply.
    """
    to = next((line for line in reply.split("\r\n") if line.lower().startswith(("to:", "t:"))), "")
    laddr = sock.getsockname()[0]
    ack = (
        f"ACK {uri} SIP/2.0\r\n"
        + via
        + "Max-Forwards: 70\r\n"
        f"Route: {args.ack_route}\r\n"
        f"From: <sip:{args.from_user}@{laddr}>;tag={tag}\r\n"
        f"{to}\r\n"
        f"Call-ID: {call_id}\r\n"
        "CSeq: 1 ACK\r\n"
        "Content-Length: 0\r\n\r\n"
    )
    sock.sendto(ack.encode(), (args.host, args.port))
    sock.settimeout(args.ack_wait)
    late = []
    while True:
        try:
            late.append(sock.recv(65535).decode(errors="replace").split("\r\n", 1)[0])
        except TimeoutError:
            break
    if late:
        print(f"ACK -> {len(late)} message(s) after the ACK: {'; '.join(late)}")
        return 1
    print(f"ACK -> absorbed: nothing came back in {args.ack_wait:g} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
