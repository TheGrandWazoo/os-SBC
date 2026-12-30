#!/usr/bin/env python3
"""Stand-in PBX and carrier for the CI service test: answers SIP on UDP and TCP.

Listens on every ADDR:PORT given, UDP and TCP, and answers each request
with a final reply whose reason phrase says who answered and where the
request came from, so a probe on the other side of the SBC can check the
route taken. A request that came over TCP says so, and is answered on its
connection (#152):

    SIP/2.0 486 Busy pbx from 127.0.0.4:5070
    SIP/2.0 486 Busy pbx over TCP from 127.0.0.4:41532

A PBX tells carrier calls from phone calls by the source address, the
SBC's carrier LAN address or its LAN address (ADR-SBC-0022), and so do the
CI checks.

OPTIONS get 200, INVITE gets 486, ACK is ignored, anything else gets 200.
A REGISTER's 200 lists the Contacts it carried, as a registrar's would, and
the responder logs them, so a test can see what the SBC stored.

Authentication, for the ban tests (FR-SBC-SEC-0006): a request carrying
Authorization or Proxy-Authorization gets 401, as a wrong password would,
with stale=true when the username is "stale". A REGISTER to user
"challenge" without credentials gets a first 401 challenge, and one to user
"forbidden" gets 403.

Toll fraud (DES-SBC-0004): an INVITE to a user starting "ring" gets 180
Ringing, and 486 only RING_SECONDS later, so the call holds a place in the
SBC's concurrent limit for a while; one to user "redirect" gets 302 with a
Contact.

Glare (#178): a re-INVITE (an INVITE with a To tag) to a user starting
"glare" gets 491 Request Pending, as a far end does when both sides
re-INVITE at once. The first INVITE to that user is answered as any other.

Topology hiding (I-SEC-2, DES-SBC-0001 4.7), with options before the
listeners:
  --answer  INVITE gets 200 OK with a Contact at the listener's own address
            (with transport=tcp over TCP, as PJSIP writes it) and an SDP
            answer, so a probe can ACK and BYE (BYE gets 200)
  --pbx     every reply carries a PBX's Server and User-Agent, and the SDP
            names the PBX (s=Asterisk), as FreePBX's do; every reply also
            carries P-Asserted-Identity and P-Preferred-Identity with
            internal hosts (ADR-SBC-0019), the second as a bare URI
  --dump    every message received is printed in full, each line after
            "  | ", so a test can look for what must not get through

SIP over TLS (#105): a listener written tls:NAME=ADDR:PORT takes TLS on TCP
only, with --cert=FILE and --key=FILE as its certificate; its replies say
"over TLS". The handshake runs when the connection is accepted.

Standard library only. Runs until killed.

    sip_responder.py pbx=192.0.2.20:5060 carrier=198.51.100.5:5060
    sip_responder.py --answer --pbx --dump pbx=192.0.2.20:5060
    sip_responder.py --cert=c.pem --key=k.pem tls:carrier-tls=198.51.100.8:5062
"""

from __future__ import annotations

import functools
import selectors
import socket
import ssl
import sys
import time

COPY = ("via", "v", "from", "f", "to", "t", "call-id", "i", "cseq")
CONTACT = ("contact", "m")
AUTH = ("authorization", "proxy-authorization")
CHALLENGE = 'WWW-Authenticate: Digest realm="ci", nonce="n1", algorithm=MD5'
REDIRECT = "Contact: <sip:+18765550100@203.0.113.9>"
RING_SECONDS = 4.0
PBX_PRODUCT = "FPBX-17.0.35(22.12.0)"
PBX_IDENTITY = ('P-Asserted-Identity: "Lab test" <sip:7999@10.20.30.42>',
                "P-Preferred-Identity: sip:7999@pbx.local")


def headers(request: str, names: tuple[str, ...]) -> list[str]:
    found = []
    for line in request.split("\r\n")[1:]:
        if not line:
            break
        if line.split(":", 1)[0].strip().lower() in names:
            found.append(line)
    return found


def sdp(addr: str, name: str) -> str:
    """A one-stream audio SDP at addr, with session name name."""
    return (f"v=0\r\no=- 1 1 IN IP4 {addr}\r\ns={name}\r\nc=IN IP4 {addr}\r\n"
            "t=0 0\r\nm=audio 10000 RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\n")


def dump(msg: str) -> str:
    """msg with each line after "  | ", for grep in the log."""
    return "\n".join("  | " + line for line in msg.rstrip("\r\n").split("\r\n"))


def reply(request: str, status: str, extra: tuple[str, ...] = (), body: str = "") -> str:
    out = [f"SIP/2.0 {status}"]
    copy = COPY + CONTACT if request.startswith("REGISTER ") else COPY
    for line in request.split("\r\n")[1:]:
        if not line:
            break
        name = line.split(":", 1)[0].strip().lower()
        if name in copy:
            if name in ("to", "t") and ";tag=" not in line:
                line += ";tag=responder"
            out.append(line)
    if body:
        extra = tuple(extra) + ("Content-Type: application/sdp",)
    return "\r\n".join(out + list(extra) + [f"Content-Length: {len(body)}", "", body])


def to_user(request: str) -> str:
    """The user part of the To URI, '' if there is none."""
    for line in headers(request, ("to", "t")):
        uri = line.split(":", 1)[1].strip().strip("<").split(">", 1)[0]
        if uri.startswith("sip:") and "@" in uri:
            return uri[4:].split("@", 1)[0]
    return ""


def has_to_tag(request: str) -> bool:
    """True for a request inside a dialog: its To header has a tag."""
    return any(";tag=" in line for line in headers(request, ("to", "t")))


def answer(request: str, src: str) -> tuple[str, tuple[str, ...]]:
    """Status line and extra headers for a request (see the module docstring)."""
    method = request.split(" ", 1)[0]
    credentials = headers(request, AUTH)
    if credentials:
        if 'username="stale"' in credentials[0]:
            return f"401 Unauthorized stale {src}", (CHALLENGE + ", stale=true",)
        return f"401 Unauthorized {src}", (CHALLENGE,)
    if method == "REGISTER" and to_user(request) == "challenge":
        return f"401 Unauthorized challenge {src}", (CHALLENGE,)
    if method == "REGISTER" and to_user(request) == "forbidden":
        return f"403 Forbidden {src}", ()
    if method == "INVITE" and to_user(request).startswith("ring"):
        return f"180 Ringing {src}", ()
    if method == "INVITE" and to_user(request) == "redirect":
        return f"302 Moved {src}", (REDIRECT,)
    if method == "INVITE" and to_user(request).startswith("glare") and has_to_tag(request):
        return f"491 Request Pending {src}", ()
    return (f"486 Busy {src}" if method == "INVITE" else f"200 OK {src}"), ()


def frames(buf: bytes) -> tuple[list[bytes], bytes]:
    """Whole SIP messages at the front of a TCP stream, and the rest.

    A message ends after its headers and Content-Length bytes of body
    (RFC 3261 18.3); a missing Content-Length means no body.
    """
    out = []
    while True:
        end = buf.find(b"\r\n\r\n")
        if end < 0:
            return out, buf
        length = 0
        for line in buf[:end].split(b"\r\n")[1:]:
            name, _, value = line.partition(b":")
            if name.strip().lower() in (b"content-length", b"l"):
                length = int(value.strip() or b"0")
        if len(buf) < end + 4 + length:
            return out, buf
        out.append(buf[:end + 4 + length])
        buf = buf[end + 4 + length:]


def send_udp(sock: socket.socket, peer: tuple, msg: str) -> None:
    sock.sendto(msg.encode(), peer)


def send_tcp(sock: socket.socket, msg: str) -> None:
    sock.sendall(msg.encode())


def main() -> int:
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    flags = {a for a in sys.argv[1:] if a.startswith("--") and "=" not in a}
    unknown = flags - {"--answer", "--pbx", "--dump"} | (set(options) - {"cert", "key"})
    if unknown:
        print(f"unknown option {min(unknown)}", file=sys.stderr)
        return 2
    context = None
    if "cert" in options:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(options["cert"], options.get("key"))
    sel = selectors.DefaultSelector()
    for arg in (a for a in sys.argv[1:] if not a.startswith("--")):
        tls, arg = arg.startswith("tls:"), arg.removeprefix("tls:")
        name, _, addr = arg.partition("=")
        host, _, port = addr.rpartition(":")
        if tls and context is None:
            print("a tls: listener needs --cert=FILE", file=sys.stderr)
            return 2
        if not tls:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind((host, int(port)))
            sel.register(sock, selectors.EVENT_READ, ("udp", name, host, port))
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        tcp.bind((host, int(port)))
        tcp.listen(16)
        sel.register(tcp, selectors.EVENT_READ, ("listen-tls" if tls else "listen", name, host, port))
        print(f"{name} listening on {host}:{port}{' (TLS)' if tls else ''}", flush=True)
    later: list[tuple[float, object, str]] = []
    buffers: dict[socket.socket, bytes] = {}
    while True:
        now = time.monotonic()
        for item in [i for i in later if i[0] <= now]:
            later.remove(item)
            item[1](item[2])
        wait = min((i[0] for i in later), default=now + 1.0) - now
        for key, _ in sel.select(max(0.0, wait)):
            sock, (kind, name, host, port) = key.fileobj, key.data
            if kind in ("listen", "listen-tls"):
                conn, _ = sock.accept()
                if kind == "listen-tls":
                    conn.settimeout(5)
                    try:
                        conn = context.wrap_socket(conn, server_side=True)
                    except (ssl.SSLError, OSError) as exc:
                        print(f"{name} TLS handshake failed: {exc}", flush=True)
                        conn.close()
                        continue
                    conn.settimeout(None)
                buffers[conn] = b""
                sel.register(conn, selectors.EVENT_READ, ("tls" if kind == "listen-tls" else "tcp", name, host, port))
                continue
            if kind == "udp":
                data, peer = sock.recvfrom(65535)
                messages = [data]
                send = functools.partial(send_udp, sock, peer)
            else:
                peer = sock.getpeername()
                data = sock.recv(65535)
                if not data:
                    sel.unregister(sock)
                    buffers.pop(sock, None)
                    sock.close()
                    continue
                messages, buffers[sock] = frames(buffers[sock] + data)
                send = functools.partial(send_tcp, sock)
            for data in messages:
                handle(data.decode(errors="replace"), kind, name, host, port, peer, flags, send, later)


def handle(msg, kind, name, host, port, peer, flags, send, later) -> None:
    """Answer one request (see the module docstring)."""
    method = msg.split(" ", 1)[0]
    over = {"tcp": " over TCP", "tls": " over TLS"}.get(kind, "")
    print(f"{name} got {msg.split(chr(13), 1)[0]}{over} from {peer[0]}:{peer[1]}", flush=True)
    if "--dump" in flags:
        print(dump(msg), flush=True)
    if method == "REGISTER":
        for line in headers(msg, CONTACT):
            print(f"{name} stored {line}", flush=True)
    if method == "ACK" or method.startswith("SIP/"):
        return
    src = f"{name}{over} from {peer[0]}:{peer[1]}"
    status, extra = answer(msg, src)
    body = ""
    if "--answer" in flags and method == "INVITE" and status.startswith("486 "):
        status = f"200 OK {src}"
        transport = f";transport={kind}" if kind in ("tcp", "tls") else ""
        extra = (f"Contact: <sip:{name}@{host}:{port}{transport}>",)
        body = sdp(host, "Asterisk" if "--pbx" in flags else name)
    if "--pbx" in flags:
        extra = tuple(extra) + (f"Server: {PBX_PRODUCT}", f"User-Agent: {PBX_PRODUCT}") + PBX_IDENTITY
    send(reply(msg, status, extra, body))
    if status.startswith("180 "):
        later.append((time.monotonic() + RING_SECONDS, send, reply(msg, f"486 Busy {src}")))


if __name__ == "__main__":
    sys.exit(main())
