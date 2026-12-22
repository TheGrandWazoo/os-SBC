#!/usr/bin/env python3
"""Stand-in PBX and carrier for the CI service test: answers SIP on UDP.

Listens on every ADDR:PORT given and answers each request with a final
reply whose reason phrase says who answered and where the request came
from, so a probe on the other side of the SBC can check the route taken:

    SIP/2.0 486 Busy pbx-trunk from 127.0.0.3:5080

OPTIONS get 200, INVITE gets 486, ACK is ignored, anything else gets 200.
A REGISTER's 200 lists the Contacts it carried, as a registrar's would, and
the responder logs them, so a test can see what the SBC stored.

Authentication, for the ban tests (FR-SBC-SEC-0006): a request carrying
Authorization or Proxy-Authorization gets 401, as a wrong password would,
with stale=true when the username is "stale". A REGISTER to user
"challenge" without credentials gets a first 401 challenge, and one to user
"forbidden" gets 403.
Standard library only. Runs until killed.

    sip_responder.py pbx=192.0.2.20:5060 pbx-trunk=192.0.2.20:5080 carrier=198.51.100.5:5060
"""

from __future__ import annotations

import selectors
import socket
import sys

COPY = ("via", "v", "from", "f", "to", "t", "call-id", "i", "cseq")
CONTACT = ("contact", "m")
AUTH = ("authorization", "proxy-authorization")
CHALLENGE = 'WWW-Authenticate: Digest realm="ci", nonce="n1", algorithm=MD5'


def headers(request: str, names: tuple[str, ...]) -> list[str]:
    found = []
    for line in request.split("\r\n")[1:]:
        if not line:
            break
        if line.split(":", 1)[0].strip().lower() in names:
            found.append(line)
    return found


def reply(request: str, status: str, extra: tuple[str, ...] = ()) -> str:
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
    return "\r\n".join(out + list(extra) + ["Content-Length: 0", "", ""])


def to_user(request: str) -> str:
    """The user part of the To URI, '' if there is none."""
    for line in headers(request, ("to", "t")):
        uri = line.split(":", 1)[1].strip().strip("<").split(">", 1)[0]
        if uri.startswith("sip:") and "@" in uri:
            return uri[4:].split("@", 1)[0]
    return ""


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
    return (f"486 Busy {src}" if method == "INVITE" else f"200 OK {src}"), ()


def main() -> int:
    sel = selectors.DefaultSelector()
    for arg in sys.argv[1:]:
        name, _, addr = arg.partition("=")
        host, _, port = addr.rpartition(":")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((host, int(port)))
        sel.register(sock, selectors.EVENT_READ, name)
        print(f"{name} listening on {host}:{port}", flush=True)
    while True:
        for key, _ in sel.select():
            sock, name = key.fileobj, key.data
            data, peer = sock.recvfrom(65535)
            msg = data.decode(errors="replace")
            method = msg.split(" ", 1)[0]
            print(f"{name} got {msg.split(chr(13), 1)[0]} from {peer[0]}:{peer[1]}", flush=True)
            if method == "REGISTER":
                for line in headers(msg, CONTACT):
                    print(f"{name} stored {line}", flush=True)
            if method == "ACK" or method.startswith("SIP/"):
                continue
            status, extra = answer(msg, f"{name} from {peer[0]}:{peer[1]}")
            sock.sendto(reply(msg, status, extra).encode(), peer)


if __name__ == "__main__":
    sys.exit(main())
