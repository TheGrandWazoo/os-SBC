#!/usr/bin/env python3
"""Lab carrier simulator: SIP calls whose media comes from moving addresses.

Imitates carriers whose media servers are not their signalling server
(AT&T style, #48), and the PBX side of an outbound call, so the SBC's media
relay can be checked end to end in the lab (DES-SBC-0002, #58). With an
attacker address it also sprays the relay port, for the RTP bleed spike (#10).

Every RTP packet a carrier media leg sends comes back to it if the call works
both ways: the PBX side echoes (FreePBX extension 7000 runs Echo(); the
``pbx-call`` stub echoes from the first packet, early media included). Each
phase passes when the active leg gets at least half of what it sent back, and
the legs the media moved away from get almost nothing.

Roles (standard library only, UDP):

  carrier-answer  wait for the SBC's INVITE; 183 with SDP for --early, then
                  200 with SDP for --answer, then a re-INVITE to --reinvite
  carrier-call    call --to through the SBC; SDP names --sdp, RTP comes from
                  --rtp-from (an address, or address:port), then a re-INVITE
                  to --reinvite. With --user and --secret-file it answers the
                  PBX's digest challenge, so from a non-trunk address it is a
                  remote phone calling out; --rtp-from with another port is
                  then a NAT that changed the phone's RTP port (#67). --pad N
                  adds an X-Pad header of N bytes to the INVITE, to make it
                  big enough for the SBC to send it to the PBX over TCP (#152)
  pbx-call        the PBX stub: call --to through the SBC from the PBX's
                  address and echo every RTP packet it receives

    carrier_sim.py carrier-answer --listen 198.51.100.10:5060 \\
        --early 198.51.100.13 --answer 198.51.100.14 --reinvite 198.51.100.15
    carrier_sim.py pbx-call --listen 192.168.202.20:5090 --sbc 192.168.202.1:5060 --to 15550100

Exit status: 0 every phase passed, 1 a phase failed, 2 the call failed.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import re
import selectors
import socket
import struct
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

COMPACT = {"v": "via", "f": "from", "t": "to", "i": "call-id", "m": "contact",
           "l": "content-length", "c": "content-type"}
PTIME = 0.02
PAYLOAD = b"\xff" * 160  # 20 ms of PCMU silence
URI_HOST = re.compile(r"sips?:(?:[^@;>]*@)?(\[[^\]]+\]|[^:;>?]+)(?::(\d+))?")

Addr = tuple[str, int]


# --- SIP messages -----------------------------------------------------------

@dataclass
class Msg:
    first: str
    headers: list[tuple[str, str]]
    body: str = ""
    src: Addr | None = None

    @property
    def is_request(self) -> bool:
        return not self.first.startswith("SIP/2.0 ")

    @property
    def method(self) -> str:
        if self.is_request:
            return self.first.split(" ", 1)[0]
        return self.get("cseq").split()[-1]

    @property
    def status(self) -> int:
        return 0 if self.is_request else int(self.first.split(" ")[1])

    def all(self, name: str) -> list[str]:
        """Every value of a header, comma-separated lists split (outside <>)."""
        name = name.lower()
        out: list[str] = []
        for n, v in self.headers:
            if COMPACT.get(n.lower(), n.lower()) == name:
                out.extend(split_list(v))
        return out

    def get(self, name: str) -> str:
        name = name.lower()
        for n, v in self.headers:
            if COMPACT.get(n.lower(), n.lower()) == name:
                return v
        return ""


def split_list(value: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in value:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def parse(data: bytes, src: Addr | None = None) -> Msg:
    text = data.decode(errors="replace")
    head, _, body = text.partition("\r\n\r\n")
    lines = head.split("\r\n")
    headers = []
    for line in lines[1:]:
        if line[:1] in (" ", "\t") and headers:  # folded line
            headers[-1] = (headers[-1][0], headers[-1][1] + " " + line.strip())
        elif ":" in line:
            n, _, v = line.partition(":")
            headers.append((n.strip(), v.strip()))
    return Msg(lines[0], headers, body, src)


def build(first: str, headers: list[tuple[str, str]], body: str = "") -> bytes:
    lines = [first] + [f"{n}: {v}" for n, v in headers]
    if body:
        lines.append("Content-Type: application/sdp")
    lines.append(f"Content-Length: {len(body.encode())}")
    return ("\r\n".join(lines) + "\r\n\r\n" + body).encode()


def uri_of(value: str) -> str:
    """The URI of a name-addr (<sip:...>) or addr-spec header value."""
    if "<" in value:
        return value[value.index("<") + 1:value.index(">")]
    return value.split(";", 1)[0].strip()


def host_port(uri: str) -> Addr:
    m = URI_HOST.search(uri)
    if not m:
        raise ValueError(f"no host in {uri!r}")
    return m.group(1).strip("[]"), int(m.group(2) or 5060)


def tag_of(value: str) -> str:
    m = re.search(r";\s*tag=([^;>\s]+)", value.split(">")[-1] if ">" in value else value)
    return m.group(1) if m else ""


def new_tag() -> str:
    return f"{random.getrandbits(32):08x}"


def branch() -> str:
    return f"z9hG4bK{random.getrandbits(48):012x}"


def sdp(ip: str, port: int, version: int) -> str:
    return "\r\n".join([
        "v=0", f"o=sim 1 {version} IN IP4 {ip}", "s=-", f"c=IN IP4 {ip}", "t=0 0",
        f"m=audio {port} RTP/AVP 0 8", "a=rtpmap:0 PCMU/8000", "a=rtpmap:8 PCMA/8000",
        "a=ptime:20", "a=sendrecv", ""])


def sdp_media(body: str) -> Addr:
    """The audio address of an SDP: media-level c= wins over session-level."""
    ip, port, in_audio = "", 0, False
    for line in body.replace("\r\n", "\n").split("\n"):
        if line.startswith("m="):
            in_audio = line.startswith("m=audio ")
            if in_audio:
                port = int(line.split()[1])
        elif line.startswith("c=") and (in_audio or not port):
            ip = line.split()[-1].split("/")[0]
    if not ip or not port:
        raise ValueError("no audio address in SDP")
    return ip, port


def response(req: Msg, status: str, contact: str = "", to_tag: str = "",
             body: str = "") -> bytes:
    hdrs: list[tuple[str, str]] = [("Via", v) for v in req.all("via")]
    to = req.get("to")
    if to_tag and not tag_of(to):
        to += f";tag={to_tag}"
    hdrs += [("From", req.get("from")), ("To", to), ("Call-ID", req.get("call-id")),
             ("CSeq", req.get("cseq"))]
    code = int(status.split()[0])
    if req.method == "INVITE" and 100 < code < 300:
        hdrs += [("Record-Route", r) for r in req.all("record-route")]
    if contact and code > 100:
        hdrs.append(("Contact", f"<{contact}>"))
    return build(f"SIP/2.0 {status}", hdrs, body)


def digest(challenge: str, method: str, uri: str, user: str, secret: str) -> str:
    """Authorization value answering a Digest challenge (RFC 2617, MD5)."""
    p = dict(re.findall(r'(\w+)="?([^",]*)"?', challenge.split(None, 1)[1]))
    ha1 = hashlib.md5(f"{user}:{p['realm']}:{secret}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
    parts = [f'username="{user}"', f'realm="{p["realm"]}"', f'nonce="{p["nonce"]}"', f'uri="{uri}"']
    if "auth" in [q.strip() for q in p.get("qop", "").split(",")]:
        cnonce, nc = f"{random.getrandbits(32):08x}", "00000001"
        resp = hashlib.md5(f"{ha1}:{p['nonce']}:{nc}:{cnonce}:auth:{ha2}".encode()).hexdigest()
        parts += [f'response="{resp}"', "qop=auth", f"nc={nc}", f'cnonce="{cnonce}"']
    else:
        resp = hashlib.md5(f"{ha1}:{p['nonce']}:{ha2}".encode()).hexdigest()
        parts.append(f'response="{resp}"')
    parts.append("algorithm=MD5")
    if "opaque" in p:
        parts.append(f'opaque="{p["opaque"]}"')
    return "Digest " + ", ".join(parts)


@dataclass
class Dialog:
    call_id: str
    local: str           # our From/To value, with our tag
    remote: str          # theirs, with their tag
    local_contact: str
    remote_target: str
    route_set: list[str]
    via: Addr
    cseq: int = 1

    def next_hop(self) -> Addr:
        if self.route_set and ";lr" in uri_of(self.route_set[0]):
            return host_port(uri_of(self.route_set[0]))
        return host_port(self.remote_target)

    def request(self, method: str, body: str = "", cseq: int | None = None,
                extra: list[tuple[str, str]] | None = None) -> bytes:
        if cseq is None:
            self.cseq += 1
            cseq = self.cseq
        hdrs = [("Via", f"SIP/2.0/UDP {self.via[0]}:{self.via[1]};branch={branch()};rport"),
                ("Max-Forwards", "70"), ("From", self.local), ("To", self.remote),
                ("Call-ID", self.call_id), ("CSeq", f"{cseq} {method}")]
        hdrs += [("Route", r) for r in self.route_set]
        hdrs.append(("Contact", f"<{self.local_contact}>"))
        hdrs += extra or []
        return build(f"{method} {self.remote_target} SIP/2.0", hdrs, body)


# --- RTP --------------------------------------------------------------------

class Leg:
    """One RTP endpoint: sends a 50 pps stream when started; counts, and
    optionally echoes, what it receives."""

    def __init__(self, engine: Engine, name: str, addr: Addr, ssrc: int,
                 echo: bool = False):
        self.name, self.addr, self.ssrc, self.echo = name, addr, ssrc, echo
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(addr)
        self.sock.setblocking(False)
        self.target: Addr | None = None
        self.sending = False
        self.next_send = 0.0
        self.seq = random.getrandbits(16)
        self.ts = random.getrandbits(32)
        self.tx = self.rx = 0
        self.rx_from: Counter[Addr] = Counter()
        self.rx_ssrc: Counter[int] = Counter()
        engine.add_leg(self)

    def start(self, target: Addr) -> None:
        self.target, self.sending, self.next_send = target, True, time.monotonic()

    def stop(self) -> None:
        self.sending = False

    def due(self) -> float | None:
        return self.next_send if self.sending else None

    def tick(self, now: float) -> None:
        if not self.sending or self.target is None:
            return
        if now - self.next_send > 0.2:  # fell behind: do not burst
            self.next_send = now
        while now >= self.next_send:
            hdr = struct.pack("!BBHII", 0x80, 0, self.seq & 0xFFFF, self.ts & 0xFFFFFFFF, self.ssrc)
            self.sock.sendto(hdr + PAYLOAD, self.target)
            self.seq, self.ts, self.tx = self.seq + 1, self.ts + 160, self.tx + 1
            self.next_send += PTIME

    def readable(self) -> None:
        try:
            data, peer = self.sock.recvfrom(2048)
        except BlockingIOError:
            return
        self.rx += 1
        self.rx_from[peer] += 1
        if len(data) >= 12:
            self.rx_ssrc[struct.unpack("!I", data[8:12])[0]] += 1
        if self.echo:
            self.sock.sendto(data, peer)
            self.tx += 1


# --- event loop -------------------------------------------------------------

class Engine:
    def __init__(self, listen: Addr, verbose: bool = False):
        self.listen = listen
        self.verbose = verbose
        self.sel = selectors.DefaultSelector()
        self.sip = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sip.bind(listen)
        self.sip.setblocking(False)
        self.sel.register(self.sip, selectors.EVENT_READ, None)
        self.legs: list[Leg] = []
        self.inbox: list[Msg] = []
        self.on_other: Callable[[Msg], None] = lambda m: None

    def add_leg(self, leg: Leg) -> None:
        self.legs.append(leg)
        self.sel.register(leg.sock, selectors.EVENT_READ, leg)

    def send(self, data: bytes, dst: Addr) -> None:
        if self.verbose:
            first = data.split(b"\r\n", 1)[0].decode()
            print(f">> {dst[0]}:{dst[1]} {first}", flush=True)
        self.sip.sendto(data, dst)

    def pump(self, until: float) -> None:
        now = time.monotonic()
        dues = [d for d in (leg.due() for leg in self.legs) if d is not None]
        timeout = max(0.0, min([until - now] + [d - now for d in dues]))
        for key, _ in self.sel.select(timeout):
            if key.data is None:
                try:
                    data, peer = self.sip.recvfrom(65535)
                except BlockingIOError:
                    continue
                msg = parse(data, peer)
                if self.verbose:
                    print(f"<< {peer[0]}:{peer[1]} {msg.first}", flush=True)
                self.inbox.append(msg)
            else:
                key.data.readable()
        now = time.monotonic()
        for leg in self.legs:
            leg.tick(now)

    def wait(self, match: Callable[[Msg], bool], timeout: float,
             resend: tuple[bytes, Addr] | None = None) -> Msg | None:
        """Run until a message matches, handing the others to on_other.
        Retransmits ``resend`` every 0.5 s, as a UDP client would."""
        end = time.monotonic() + timeout
        next_resend = time.monotonic() + 0.5
        while True:
            while self.inbox:
                msg = self.inbox.pop(0)
                if match(msg):
                    return msg
                self.on_other(msg)
            now = time.monotonic()
            if now >= end:
                return None
            if resend and now >= next_resend:
                self.send(*resend)
                next_resend = now + 0.5
            self.pump(min(end, next_resend) if resend else end)

    def run(self, seconds: float) -> None:
        self.wait(lambda m: False, seconds)


# --- phases and verdicts ----------------------------------------------------

@dataclass
class Phase:
    name: str
    active: str | None                       # leg whose stream must come back
    quiet: list[str] = field(default_factory=list)  # legs media moved away from
    counts: dict[str, tuple[int, int]] = field(default_factory=dict)  # name -> (tx, rx)

    def verdict(self) -> tuple[bool, str]:
        if self.active is None:
            return True, "no check"
        tx, rx = self.counts.get(self.active, (0, 0))
        if tx == 0:
            return False, f"{self.active} sent nothing"
        notes = []
        ok = rx >= tx * 0.5
        notes.append(f"{self.active} got back {rx}/{tx}")
        for name in self.quiet:
            stray = self.counts.get(name, (0, 0))[1]
            if stray > tx * 0.1:
                ok = False
                notes.append(f"{name} still got {stray}")
        return ok, "; ".join(notes)


class Recorder:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.phases: list[Phase] = []
        self._start: dict[str, tuple[int, int]] = {}
        self._phase: Phase | None = None

    def snap(self) -> dict[str, tuple[int, int]]:
        return {leg.name: (leg.tx, leg.rx) for leg in self.engine.legs}

    def begin(self, phase: Phase) -> None:
        self.end()
        self._phase, self._start = phase, self.snap()

    def end(self) -> None:
        if self._phase is None:
            return
        now = self.snap()
        self._phase.counts = {n: (now[n][0] - self._start.get(n, (0, 0))[0],
                                  now[n][1] - self._start.get(n, (0, 0))[1]) for n in now}
        self.phases.append(self._phase)
        self._phase = None

    def report(self, attacker: Leg | None = None) -> int:
        self.end()
        failed = False
        for ph in self.phases:
            ok, note = ph.verdict()
            failed |= not ok
            cells = "  ".join(f"{n} tx={tx} rx={rx}" for n, (tx, rx) in ph.counts.items())
            print(f"{'PASS' if ok else 'FAIL'}  {ph.name:<12} {note}\n      {cells}")
        for leg in self.engine.legs:
            if leg.rx_from:
                srcs = ", ".join(f"{a}:{p} x{c}" for (a, p), c in leg.rx_from.most_common(4))
                print(f"      {leg.name} received from {srcs}")
        if attacker is not None:
            verdict = "RTP BLEED: the attacker received call audio" if attacker.rx else \
                "no bleed: the attacker received nothing"
            print(f"{'INFO':<5} attacker     sent {attacker.tx}, received {attacker.rx}: {verdict}")
        return 1 if failed else 0


# --- roles ------------------------------------------------------------------

def addr(text: str, default_port: int = 5060) -> Addr:
    host, _, port = text.rpartition(":") if ":" in text else (text, "", "")
    return host, int(port or default_port)


def carrier_answer(a: argparse.Namespace) -> int:
    """I-TRK-5: outbound call whose carrier media moves at 183, 200 and re-INVITE."""
    eng = Engine(addr(a.listen), a.verbose)
    rec = Recorder(eng)
    contact = f"sip:carrier@{eng.listen[0]}:{eng.listen[1]}"
    legs = {}
    for n, (name, ip) in enumerate([("early", a.early), ("answer", a.answer), ("reinvite", a.reinvite)]):
        if ip:
            legs[name] = Leg(eng, f"{name}@{ip}", (ip, a.media_port + 2 * n), 0x5100 + n)
    attacker = Leg(eng, f"attacker@{a.attacker}", (a.attacker, a.media_port + 10), 0xBAD) if a.attacker else None

    inv = eng.wait(lambda m: m.is_request and m.method == "INVITE", a.timeout)
    if inv is None:
        print("no INVITE arrived", file=sys.stderr)
        return 2
    relay = sdp_media(inv.body)
    tag = new_tag()
    eng.send(response(inv, "100 Trying"), inv.src)
    first = "early" if "early" in legs else "answer"
    if "early" in legs:
        eng.send(response(inv, "183 Session Progress", contact, tag,
                          sdp(*legs["early"].addr, 1)), inv.src)
        legs["early"].start(relay)
        rec.begin(Phase("183 early", legs["early"].name))
        eng.run(a.phase)
    ok200 = response(inv, "200 OK", contact, tag, sdp(*legs["answer"].addr, 2))
    eng.send(ok200, inv.src)
    if first == "early":
        legs["early"].stop()
    legs["answer"].start(relay)
    quiet = [legs["early"].name] if "early" in legs else []
    rec.begin(Phase("200 answer", legs["answer"].name, quiet))
    if attacker:
        attacker.start(relay)
    ack = eng.wait(lambda m: m.is_request and m.method == "ACK", 5, (ok200, inv.src))
    if ack is None:
        print("no ACK for the 200 OK", file=sys.stderr)
        return 2
    eng.run(a.phase)

    dlg = Dialog(inv.get("call-id"), response_to(inv, tag), inv.get("from"), contact,
                 uri_of(inv.get("contact")), inv.all("record-route"), eng.listen,
                 cseq=random.randint(100, 900))
    eng.on_other = lambda m: answer_in_dialog(eng, m, contact, dlg=dlg)
    if "reinvite" in legs:
        if not reinvite(eng, dlg, legs["answer"], legs["reinvite"], rec, quiet + [legs["answer"].name]):
            return 2
        eng.run(a.phase)
    hang_up(eng, dlg)
    for leg in eng.legs:
        leg.stop()
    return rec.report(attacker)


def carrier_call(a: argparse.Namespace) -> int:
    """I-TRK-4/6: inbound call; SDP names one server, RTP comes from another,
    then a re-INVITE moves media to a third."""
    eng = Engine(addr(a.listen), a.verbose)
    rec = Recorder(eng)
    contact = f"sip:carrier@{eng.listen[0]}:{eng.listen[1]}"
    sbc = addr(a.sbc)
    sdp_addr = (a.sdp, a.media_port)
    rtp_addr = addr(a.rtp_from, a.media_port + 2) if a.rtp_from else sdp_addr
    sdp_leg = Leg(eng, f"sdp@{a.sdp}:{a.media_port}", sdp_addr, 0x6100)
    rtp_leg = sdp_leg if rtp_addr == sdp_addr else \
        Leg(eng, f"rtp@{rtp_addr[0]}:{rtp_addr[1]}", rtp_addr, 0x6101)
    auth = None
    if a.user:
        with open(a.secret_file, encoding="utf-8") as f:
            auth = (a.user, f.read().strip())
    re_leg = Leg(eng, f"reinvite@{a.reinvite}", (a.reinvite, a.media_port + 4), 0x6102) if a.reinvite else None
    attacker = Leg(eng, f"attacker@{a.attacker}", (a.attacker, a.media_port + 10), 0xBAD) if a.attacker else None

    tag = new_tag()
    caller = f"<sip:{a.user}@{sbc[0]}>" if a.user else f"<{contact}>"
    dlg = Dialog(f"{random.getrandbits(64):016x}@sim", f"{caller};tag={tag}",
                 f"<sip:{a.to}@{sbc[0]}>", contact, f"sip:{a.to}@{sbc[0]}:{sbc[1]}", [],
                 eng.listen, cseq=1)
    offer = sdp(a.sdp, a.media_port, 1)
    pad = [("X-Pad", "0" * a.pad)] if a.pad else []
    invite = dlg.request("INVITE", offer, cseq=1, extra=pad)
    final = place_call(eng, dlg, invite, sbc, a.timeout, auth=auth, body=offer, extra=pad)
    if final is None:
        return 2
    relay = sdp_media(final.body)
    eng.on_other = lambda m: answer_in_dialog(eng, m, contact, dlg=dlg)

    if attacker:
        attacker.start(relay)
    if a.rtp_delay:
        rec.begin(Phase("before RTP", None))
        eng.run(a.rtp_delay)
    rtp_leg.start(relay)
    # Asymmetric RTP: once the relay latches, nothing should go to the SDP address.
    quiet = [] if rtp_leg is sdp_leg else [sdp_leg.name]
    rec.begin(Phase("answered", rtp_leg.name, quiet))
    eng.run(a.phase)
    if re_leg is not None:
        moved = [rtp_leg.name] + ([sdp_leg.name] if sdp_leg is not rtp_leg else [])
        if not reinvite(eng, dlg, rtp_leg, re_leg, rec, moved):
            return 2
        eng.run(a.phase)
    hang_up(eng, dlg)
    for leg in eng.legs:
        leg.stop()
    return rec.report(attacker)


def pbx_call(a: argparse.Namespace) -> int:
    """The PBX side of an outbound call: call through the SBC and echo RTP."""
    eng = Engine(addr(a.listen), a.verbose)
    contact = f"sip:pbx@{eng.listen[0]}:{eng.listen[1]}"
    sbc = addr(a.sbc)
    echo = Leg(eng, f"pbx@{eng.listen[0]}", (eng.listen[0], a.media_port), 0x7100, echo=True)
    attacker = Leg(eng, f"attacker@{a.attacker}", (a.attacker, a.media_port + 10), 0xBAD) if a.attacker else None
    tag = new_tag()
    dlg = Dialog(f"{random.getrandbits(64):016x}@pbx", f"<sip:pbx@{eng.listen[0]}>;tag={tag}",
                 f"<sip:{a.to}@{sbc[0]}>", contact, f"sip:{a.to}@{sbc[0]}:{sbc[1]}", [],
                 eng.listen, cseq=1)
    invite = dlg.request("INVITE", sdp(eng.listen[0], a.media_port, 1), cseq=1)
    done = {"bye": False}
    version = [1]

    def relay_seen(m: Msg) -> None:
        if attacker and m.body and not attacker.sending:
            attacker.start(sdp_media(m.body))

    def other(m: Msg) -> None:
        if m.is_request and m.method == "BYE":
            done["bye"] = True
        if m.is_request and m.method == "INVITE":
            version[0] += 1
        answer_in_dialog(eng, m, contact, sdp(eng.listen[0], a.media_port, version[0]), dlg=dlg)

    eng.on_other = other
    if place_call(eng, dlg, invite, sbc, a.timeout, relay_seen) is None:
        return 2
    end = time.monotonic() + a.duration
    while not done["bye"] and time.monotonic() < end:
        eng.wait(lambda m: False, 0.5)
    if not done["bye"]:
        hang_up(eng, dlg)
    print(f"pbx echoed {echo.rx} packets")
    for ssrc, count in sorted(echo.rx_ssrc.items()):
        print(f"      from SSRC {ssrc:#x}: {count}")
    for (ip, port), count in echo.rx_from.most_common():
        print(f"      relay {ip}:{port} sent {count}")
    if attacker:
        print(f"attacker sent {attacker.tx}, received {attacker.rx}: "
              f"{'RTP BLEED' if attacker.rx else 'no bleed'}")
    return 0 if echo.rx else 1


# --- shared steps -----------------------------------------------------------

def place_call(eng: Engine, dlg: Dialog, invite: bytes, dst: Addr, timeout: float,
               on_reply: Callable[[Msg], None] = lambda m: None,
               auth: tuple[str, str] | None = None, body: str = "",
               extra: list[tuple[str, str]] | None = None) -> Msg | None:
    """Send an initial INVITE, follow its replies to the final one, ACK a 2xx
    and fill in the dialog. With auth (user, secret), a 401 or 407 is ACKed
    and the INVITE sent once more with credentials, and with extra, the
    headers the first INVITE had. Returns the 2xx, or None when the call
    failed."""
    # Match the CSeq too: a retransmitted 401 to the first INVITE can still be
    # queued, and taking it as the reply to the retry would give up before the
    # credentials were ever sent. That made the SBC look like it missed
    # failures in back-to-back runs (RES-SBC-0006 F-15, RES-SBC-0007).
    cseq = [parse(invite).get("cseq").split()[0]]

    def is_reply(m: Msg) -> bool:
        return (not m.is_request and m.method == "INVITE"
                and m.get("cseq").split()[0] == cseq[0])
    end = time.monotonic() + timeout
    for attempt in (1, 2):
        cseq[0] = parse(invite).get("cseq").split()[0]
        eng.send(invite, dst)
        m = eng.wait(is_reply, 5, (invite, dst))  # retransmit until a reply
        while m is not None and m.status < 200:
            on_reply(m)
            m = eng.wait(is_reply, max(0.0, end - time.monotonic()))
        if m is None or m.status not in (401, 407) or auth is None or attempt == 2:
            break
        # ACK the challenge in its own transaction (RFC 3261 17.1.1.3), then
        # send the INVITE again with credentials and the next CSeq.
        sent = parse(invite)
        eng.send(build(f"ACK {sent.first.split()[1]} SIP/2.0",
                       [("Via", sent.get("via")), ("Max-Forwards", "70"), ("From", sent.get("from")),
                        ("To", m.get("to")), ("Call-ID", sent.get("call-id")),
                        ("CSeq", f"{sent.get('cseq').split()[0]} ACK")]), dst)
        name, field_ = (("WWW-Authenticate", "Authorization") if m.status == 401
                        else ("Proxy-Authenticate", "Proxy-Authorization"))
        dlg.cseq += 1
        invite = dlg.request("INVITE", body, cseq=dlg.cseq,
                             extra=(extra or []) + [(field_, digest(m.get(name.lower()), "INVITE",
                                                                   sent.first.split()[1], *auth))])
    if m is None or m.status >= 300:
        print(f"call failed: {m.first if m else 'no final reply'}", file=sys.stderr)
        return None
    on_reply(m)
    dlg.remote = m.get("to")
    dlg.remote_target = uri_of(m.get("contact"))
    dlg.route_set = list(reversed(m.all("record-route")))
    eng.send(dlg.request("ACK", cseq=dlg.cseq), dlg.next_hop())
    return m


def response_to(inv: Msg, tag: str) -> str:
    to = inv.get("to")
    return to if tag_of(to) else f"{to};tag={tag}"


def answer_in_dialog(eng: Engine, m: Msg, contact: str, body: str = "",
                     dlg: Dialog | None = None) -> None:
    """Answer what the far side sends inside the call."""
    if not m.is_request:
        if dlg is not None and m.method == "INVITE" and 200 <= m.status < 300:
            eng.send(dlg.request("ACK", cseq=int(m.get("cseq").split()[0])), dlg.next_hop())
        return
    if m.method == "ACK":
        return
    reply_body = body if m.method == "INVITE" else ""
    eng.send(response(m, "200 OK", contact, body=reply_body), via_target(m))


def via_target(m: Msg) -> Addr:
    via = m.all("via")[0]
    sent_by = via.split()[1].split(";")[0]
    host, port = addr(sent_by)
    params = dict(p.split("=", 1) if "=" in p else (p, "") for p in via.split(";")[1:])
    host = params.get("received", host)
    if params.get("rport"):
        port = int(params["rport"])
    return host, port


def reinvite(eng: Engine, dlg: Dialog, old: Leg, new: Leg, rec: Recorder,
             quiet: list[str]) -> bool:
    req = dlg.request("INVITE", sdp(*new.addr, 3))
    cseq = dlg.cseq
    hop = dlg.next_hop()
    eng.send(req, hop)
    final = eng.wait(lambda m: not m.is_request and m.method == "INVITE" and m.status >= 200
                     and m.get("cseq").startswith(f"{cseq} "), 10, (req, hop))
    if final is None or final.status >= 300 or not final.body:
        print(f"re-INVITE failed: {final.first if final else 'no reply'}", file=sys.stderr)
        return False
    eng.send(dlg.request("ACK", cseq=cseq), hop)
    old.stop()
    new.start(sdp_media(final.body))
    rec.begin(Phase("re-INVITE", new.name, sorted(set(quiet))))
    return True


def hang_up(eng: Engine, dlg: Dialog) -> None:
    bye = dlg.request("BYE")
    cseq = dlg.cseq
    eng.wait(lambda m: not m.is_request and m.method == "BYE" and m.get("cseq").startswith(f"{cseq} "),
             5, (bye, dlg.next_hop()))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="role", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--listen", required=True, help="SIP address:port to use")
    common.add_argument("--media-port", type=int, help="first RTP port (default 30000, the PBX stub 40000)")
    common.add_argument("--attacker", help="address that sprays the relay port (RTP bleed, #10)")
    common.add_argument("--timeout", type=float, default=60, help="seconds to wait for the call")
    common.add_argument("-v", "--verbose", action="store_true", help="print SIP first lines")

    s = sub.add_parser("carrier-answer", parents=[common], help="answer an outbound call (I-TRK-5)")
    s.add_argument("--early", help="media address for 183 early media (omit for no 183)")
    s.add_argument("--answer", required=True, help="media address in the 200 OK")
    s.add_argument("--reinvite", help="media address for a re-INVITE after answer")
    s.add_argument("--phase", type=float, default=4, help="seconds per phase")
    s.set_defaults(func=carrier_answer)

    s = sub.add_parser("carrier-call", parents=[common], help="call the PBX through the SBC (I-TRK-4/6)")
    s.add_argument("--sbc", required=True, help="the SBC's external SIP address:port")
    s.add_argument("--to", default="7000", help="number to call (7000 echoes in the lab)")
    s.add_argument("--sdp", required=True, help="media address written in the INVITE's SDP")
    s.add_argument("--rtp-from", help="address or address:port RTP really comes from (default: the SDP's)")
    s.add_argument("--user", help="answer the PBX's digest challenge as this user (a remote phone)")
    s.add_argument("--secret-file", help="file holding --user's secret (never on the command line)")
    s.add_argument("--reinvite", help="media address for a re-INVITE after answer")
    s.add_argument("--rtp-delay", type=float, default=0, help="seconds after answer before sending RTP")
    s.add_argument("--pad", type=int, default=0, metavar="BYTES",
                   help="add an X-Pad header this long to the INVITE (#152: over 1300 goes to the PBX over TCP)")
    s.add_argument("--phase", type=float, default=4, help="seconds per phase")
    s.set_defaults(func=carrier_call)

    s = sub.add_parser("pbx-call", parents=[common], help="the PBX stub for outbound calls")
    s.add_argument("--sbc", required=True, help="the SBC's LAN SIP address:port")
    s.add_argument("--to", default="15550100", help="number to dial")
    s.add_argument("--duration", type=float, default=60, help="hang up after this many seconds")
    s.set_defaults(func=pbx_call)

    a = p.parse_args(argv)
    if getattr(a, "user", None) and not a.secret_file:
        p.error("--user needs --secret-file")
    if a.media_port is None:
        a.media_port = 40000 if a.role == "pbx-call" else 30000
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
