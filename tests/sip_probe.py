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

Topology hiding (I-SEC-2): --from-host sets the From host, --sdp NAME adds
an SDP offer with session name NAME at the probe's address, --dump prints
every message received in full (each line after "  | "), and --dialog
(UDP INVITE) answers a 2xx with an ACK and then a BYE along the route set
the reply gave, and fails unless the BYE gets 200. With --dialog,
--reinvite CODE sends a re-INVITE with the same offer after the ACK and
fails unless its final reply is CODE (ACKed as RFC 3261 says), and
--linger SECONDS waits before the BYE, so a test can look at the call
while it is up (#178).

SIP over TLS (#105, ADR-SBC-0021): --tls sends over TLS (TCP), with
--tls-ca FILE to check the SBC's certificate against it (no check
otherwise) and --tls-name NAME for SNI and the name to check; --sdp-proto
sets the offer's media protocol, such as RTP/SAVP for an SRTP-only offer.
"""

from __future__ import annotations

import argparse
import ipaddress
import socket
import ssl
import sys
import time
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
    ap.add_argument("--expect", required=True,
                    help="final status code, 'none' for no reply, or 'tls-fail' for a failed handshake")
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
    ap.add_argument("--tls", action="store_true", help="send over TLS (TCP) instead of UDP")
    ap.add_argument("--tls-ca", metavar="FILE", help="check the server certificate against this CA file")
    ap.add_argument("--tls-name", metavar="NAME", help="SNI and the name to check; default: --host")
    ap.add_argument("--sdp-proto", default="RTP/AVP", help="media protocol of the --sdp offer")
    ap.add_argument("--to-tag", help="To tag, for a request inside a dialog")
    ap.add_argument("--to", help="To URI, if not the request URI")
    ap.add_argument("--from-user", default="probe", help="user part of the From URI")
    ap.add_argument("--ack-route", metavar="ROUTE",
                    help="ACK a negative final reply with this Route header (UDP INVITE only)")
    ap.add_argument("--ack-wait", type=float, default=3.0,
                    help="seconds to watch for retransmissions after the ACK")
    ap.add_argument("--from-host", help="host of the From URI; default: the probe's address")
    ap.add_argument("--sdp", metavar="NAME", help="add an SDP offer with session name NAME")
    ap.add_argument("--dump", action="store_true", help="print every message received in full")
    ap.add_argument("--dialog", action="store_true",
                    help="ACK a 2xx to an INVITE, then BYE along its route set (UDP only)")
    ap.add_argument("--reinvite", metavar="CODE",
                    help="with --dialog: re-INVITE before the BYE and expect this final status")
    ap.add_argument("--linger", type=float, default=0, metavar="SECONDS",
                    help="with --dialog: wait this long before the BYE")
    args = ap.parse_args()

    bind = args.bind or (source_address(args.host, args.port), 0)
    args.tcp = args.tcp or args.tls  # TLS runs over a TCP connection
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM if args.tcp else socket.SOCK_DGRAM)
    sock.bind(bind)
    sock.settimeout(args.timeout)
    laddr, lport = sock.getsockname()
    transport = "TLS" if args.tls else "TCP" if args.tcp else "UDP"
    tag, call_id = uuid.uuid4().hex[:8], uuid.uuid4().hex
    target = args.uri_host or args.host
    uri = f"sip:{target}:{args.port}" if args.method == "OPTIONS" else f"sip:100@{target}:{args.port}"
    uri = args.uri or uri
    contacts = args.contact or [f"<sip:probe@{laddr}:{lport}>"]
    via = f"Via: SIP/2.0/{transport} {laddr}:{lport};branch=z9hG4bK{uuid.uuid4().hex[:10]};rport\r\n"
    from_line = f"From: <sip:{args.from_user}@{args.from_host or laddr}>;tag={tag}\r\n"
    body = sdp(laddr, args.sdp, args.sdp_proto) if args.sdp else ""
    msg = (
        f"{args.method} {uri} SIP/2.0\r\n"
        + via
        + "Max-Forwards: 70\r\n"
        + from_line +
        f"To: <{args.to or uri}>{';tag=' + args.to_tag if args.to_tag else ''}\r\n"
        f"Call-ID: {call_id}\r\n"
        f"CSeq: 1 {args.method}\r\n"
        + "".join(f"Contact: {c}\r\n" for c in contacts)
        + "".join(f"{h}\r\n" for h in args.header)
        + ("Content-Type: application/sdp\r\n" if body else "")
        + f"Content-Length: {len(body)}\r\n\r\n" + body
    )
    if args.tcp:
        sock.connect((args.host, args.port))
        if args.tls:
            context = ssl.create_default_context(cafile=args.tls_ca) if args.tls_ca else \
                ssl._create_unverified_context()  # a test probe: the check is opt-in
            try:
                sock = context.wrap_socket(sock, server_hostname=args.tls_name or args.host)
            except (ssl.SSLError, OSError) as exc:
                print(f"{args.method} -> TLS handshake failed: {exc}")
                return 0 if args.expect == "tls-fail" else 1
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
        if args.dump:
            print(dump(reply), flush=True)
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
        if args.dialog and not args.tcp and args.method == "INVITE" and code.startswith("2"):
            return ack_and_bye(sock, args, from_line, call_id, reply)
        return 0


def sdp(addr: str, name: str, proto: str = "RTP/AVP") -> str:
    """A one-stream audio SDP offer at addr, with session name name."""
    return (f"v=0\r\no=- 1 1 IN IP4 {addr}\r\ns={name}\r\nc=IN IP4 {addr}\r\n"
            f"t=0 0\r\nm=audio 20000 {proto} 0\r\na=rtpmap:0 PCMU/8000\r\n")


def dump(msg: str) -> str:
    """msg with each line after "  | ", for grep."""
    return "\n".join("  | " + line for line in msg.rstrip("\r\n").split("\r\n"))


def reply_headers(reply: str, names: tuple[str, ...]) -> list[str]:
    """Values of the named headers, one per comma-separated entry."""
    values = []
    for line in reply.split("\r\n\r\n", 1)[0].split("\r\n")[1:]:
        name, _, value = line.partition(":")
        if name.strip().lower() in names:
            values += [v.strip() for v in value.split(",") if v.strip()]
    return values


def ack_and_bye(sock, args, from_line, call_id, reply) -> int:
    """End an answered call as its caller would (RFC 3261 12.2.1.1).

    The R-URI is the reply's Contact and the Route set is its Record-Route
    in reverse. Both go to --host:--port whatever their hosts say: the SBC
    is the only next hop, and with topology hiding its advertised address
    need not be reachable from here. With --reinvite, a re-INVITE with the
    same offer goes between the ACK and the BYE, and its final reply must
    have that status (#178); --linger waits before the BYE.
    """
    to = next((line for line in reply.split("\r\n") if line.lower().startswith(("to:", "t:"))), "")
    contact = reply_headers(reply, ("contact", "m"))
    if not contact or not to:
        print("BYE -> not sent: the 2xx has no Contact or no To")
        return 1
    target = contact[0].split("<", 1)[-1].split(">", 1)[0]
    routes = list(reversed(reply_headers(reply, ("record-route",))))
    laddr, lport = sock.getsockname()

    def request(method: str, cseq: int, branch: str, body: str = "", to_line: str = to) -> str:
        return (
            f"{method} {target} SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP {laddr}:{lport};branch={branch};rport\r\n"
            "Max-Forwards: 70\r\n"
            + "".join(f"Route: {r}\r\n" for r in routes)
            + from_line
            + f"{to_line}\r\n"
            f"Call-ID: {call_id}\r\n"
            f"CSeq: {cseq} {method}\r\n"
            + (f"Contact: <sip:probe@{laddr}:{lport}>\r\n" if method == "INVITE" else "")
            + ("Content-Type: application/sdp\r\n" if body else "")
            + f"Content-Length: {len(body)}\r\n\r\n" + body
        )

    def send(msg: str) -> None:
        sock.sendto(msg.encode(), (args.host, args.port))

    def final_reply(cseq: str) -> str | None:
        """The final reply to the request with this CSeq; None on timeout."""
        while True:
            try:
                answer = sock.recv(65535).decode(errors="replace")
            except TimeoutError:
                return None
            head = answer.split("\r\n\r\n", 1)[0] + "\r\n"
            if f"CSeq: {cseq}\r\n" not in head or answer.startswith("SIP/2.0 1"):
                continue  # a retransmitted 2xx to an earlier INVITE, or a 1xx
            if args.dump:
                print(dump(answer), flush=True)
            return answer

    send(request("ACK", 1, new_branch()))
    cseq = 2
    if args.reinvite:
        branch = new_branch()
        body = sdp(laddr, args.sdp or "probe", args.sdp_proto)
        send(request("INVITE", cseq, branch, body))
        answer = final_reply(f"{cseq} INVITE")
        if answer is None:
            print("re-INVITE -> no reply")
            return 1
        status = answer.split("\r\n", 1)[0]
        print(f"re-INVITE -> {status}")
        if status.split(" ")[1:2] != [args.reinvite]:
            return 1
        # A 2xx is ACKed end to end, a negative reply hop by hop on the
        # re-INVITE's own branch (RFC 3261 17.1.1.3).
        ok = status.split(" ")[1].startswith("2")
        send(request("ACK", cseq, new_branch() if ok else branch))
        cseq += 1
    if args.linger:
        time.sleep(args.linger)
    send(request("BYE", cseq, new_branch()))
    answer = final_reply(f"{cseq} BYE")
    if answer is None:
        print("BYE -> no reply")
        return 1
    status = answer.split("\r\n", 1)[0]
    print(f"BYE -> {status}")
    return 0 if status.split(" ")[1:2] == ["200"] else 1


def new_branch() -> str:
    return f"z9hG4bK{uuid.uuid4().hex[:10]}"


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
