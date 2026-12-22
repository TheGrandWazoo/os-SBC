#!/usr/bin/env python3
"""Spike #97 probe: SIP calls that end in every way the toll-fraud design cares about.

Uses the lab carrier simulator (../../carriers/carrier_sim.py, copied next
to this file) for SIP parsing and dialogs. No RTP: the spike checks
signalling only.

Roles:

  answer  wait for INVITEs and answer each with --code after --ring seconds
          of 180 (200 carries SDP; 3xx carries Contact --contact; "none"
          never sends a final reply). Answers CANCEL, BYE and in-dialog
          requests. Runs until --timeout.
  call    send one INVITE to --to through --sbc; print every reply. With
          --cancel-after, CANCEL while it rings. On 2xx, with --refer, send
          a REFER inside the call and print its reply; then hold --hold
          seconds and send BYE.

    sip_probe.py answer --listen 198.51.100.10:5060 --code 200 --ring 5
    sip_probe.py call --listen 192.168.202.20:5090 --sbc 192.168.202.1:5060 --to +442071234567

Exit status: 0 when the final reply was the expected --expect code (call),
1 otherwise, 2 for no final reply.
"""

from __future__ import annotations

import argparse
import random
import sys
import time

from carrier_sim import (
    Dialog,
    Engine,
    Msg,
    addr,
    build,
    new_tag,
    parse,
    response,
    sdp,
    uri_of,
    via_target,
)


def log(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def answer(a: argparse.Namespace) -> int:
    eng = Engine(addr(a.listen), a.verbose)
    contact = f"sip:probe@{eng.listen[0]}:{eng.listen[1]}"
    end = time.monotonic() + a.timeout
    ringing: dict[str, tuple[Msg, str, float]] = {}  # call-id -> (invite, tag, when final is due)
    answered: dict[str, Msg] = {}
    while time.monotonic() < end:
        eng.pump(min(end, time.monotonic() + 0.2))
        while eng.inbox:
            m = eng.inbox.pop(0)
            cid = m.get("call-id")
            if not m.is_request:
                continue
            log(f"<< {m.first} from {m.src[0]}:{m.src[1]}")
            if m.method == "INVITE" and cid not in ringing and cid not in answered:
                tag = new_tag()
                eng.send(response(m, "100 Trying"), via_target(m))
                if a.ring > 0:
                    eng.send(response(m, "180 Ringing", contact, tag), via_target(m))
                ringing[cid] = (m, tag, time.monotonic() + a.ring)
            elif m.method == "CANCEL" and cid in ringing:
                inv, tag, _ = ringing.pop(cid)
                eng.send(response(m, "200 OK"), via_target(m))
                eng.send(response(inv, "487 Request Terminated", "", tag), via_target(inv))
                log(">> 200 to CANCEL, 487 to INVITE")
            elif m.method == "ACK":
                continue
            elif m.method in ("BYE", "REFER", "OPTIONS", "INVITE", "UPDATE", "INFO", "NOTIFY"):
                eng.send(response(m, "200 OK", contact), via_target(m))
                log(f">> 200 to {m.method}")
        now = time.monotonic()
        for cid, (inv, tag, due) in list(ringing.items()):
            if a.code == "none" or now < due:
                continue
            del ringing[cid]
            code = int(a.code)
            if code == 200:
                eng.send(response(inv, "200 OK", contact, tag, sdp(eng.listen[0], 40000, 1)),
                         via_target(inv))
                answered[cid] = inv
            elif 300 <= code < 400:
                eng.send(response(inv, f"{code} Moved", a.contact, tag), via_target(inv))
            else:
                eng.send(response(inv, f"{code} Probe", "", tag), via_target(inv))
            log(f">> {code} to INVITE {cid}")
    return 0


def call(a: argparse.Namespace) -> int:
    eng = Engine(addr(a.listen), a.verbose)
    contact = f"sip:probe@{eng.listen[0]}:{eng.listen[1]}"
    sbc = addr(a.sbc)
    tag = new_tag()
    dlg = Dialog(f"{random.getrandbits(64):016x}@probe", f"<sip:{a.from_user}@{eng.listen[0]}>;tag={tag}",
                 f"<sip:{a.to}@{sbc[0]}>", contact, f"{a.scheme}:{a.to}@{sbc[0]}:{sbc[1]}", [],
                 eng.listen, cseq=1)
    if a.scheme == "tel":
        dlg.remote_target = f"tel:{a.to}"
    method = a.method
    body = sdp(eng.listen[0], 40000, 1) if method == "INVITE" else "probe"
    req = dlg.request(method, body, cseq=1)
    sent = parse(req)
    start = time.monotonic()
    cancel_at = start + a.cancel_after if a.cancel_after else None
    final: Msg | None = None
    got_any = False
    next_resend = start + 0.5
    while time.monotonic() < start + a.timeout:
        eng.pump(min(next_resend, cancel_at or next_resend))
        while eng.inbox:
            m = eng.inbox.pop(0)
            if m.is_request:
                log(f"<< {m.first}")
                eng.send(response(m, "200 OK", contact), via_target(m))
                continue
            log(f"<< {m.first}  ({m.get('cseq')})")
            if m.method == method:
                got_any = True
                if m.status >= 200:
                    final = m
            elif m.method == "CANCEL":
                pass
        if final:
            break
        now = time.monotonic()
        if cancel_at and now >= cancel_at and got_any:
            cancel_at = None
            eng.send(build(f"CANCEL {sent.first.split()[1]} SIP/2.0",
                           [("Via", sent.get("via")), ("Max-Forwards", "70"), ("From", sent.get("from")),
                            ("To", sent.get("to")), ("Call-ID", sent.get("call-id")),
                            ("CSeq", f"{sent.get('cseq').split()[0]} CANCEL")]), sbc)
            log(">> CANCEL")
        if not got_any and now >= next_resend:
            eng.send(req, sbc)
            next_resend = now + 0.5
        elif got_any:
            next_resend = now + 3600
    if final is None:
        log("no final reply")
        return 2
    if method == "INVITE" and final.status >= 300:
        eng.send(build(f"ACK {sent.first.split()[1]} SIP/2.0",
                       [("Via", sent.get("via")), ("Max-Forwards", "70"), ("From", sent.get("from")),
                        ("To", final.get("to")), ("Call-ID", sent.get("call-id")),
                        ("CSeq", f"{sent.get('cseq').split()[0]} ACK")]), sbc)
        if final.get("contact"):
            log(f"   Contact: {final.get('contact')}")
    if method == "INVITE" and 200 <= final.status < 300:
        dlg.remote = final.get("to")
        dlg.remote_target = uri_of(final.get("contact"))
        dlg.route_set = list(reversed(final.all("record-route")))
        eng.send(dlg.request("ACK", cseq=dlg.cseq), dlg.next_hop())
        if a.refer:
            refer = dlg.request("REFER", extra=[("Refer-To", f"<sip:{a.refer}@{sbc[0]}>"),
                                                ("Referred-By", f"<{contact}>")])
            cseq = dlg.cseq
            eng.send(refer, dlg.next_hop())
            r = eng.wait(lambda m: not m.is_request and m.get("cseq").startswith(f"{cseq} "), 5)
            log(f"REFER reply: {r.first if r else 'none'}")
        eng.run(a.hold)
        bye = dlg.request("BYE")
        cseq = dlg.cseq
        eng.send(bye, dlg.next_hop())
        r = eng.wait(lambda m: not m.is_request and m.get("cseq").startswith(f"{cseq} "), 5)
        log(f"BYE reply: {r.first if r else 'none'}")
    log(f"final: {final.first}")
    if a.expect and final.status != a.expect:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="role", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--listen", required=True, help="SIP address:port to use")
    common.add_argument("--timeout", type=float, default=30, help="seconds to run or wait")
    common.add_argument("-v", "--verbose", action="store_true", help="print SIP first lines")

    s = sub.add_parser("answer", parents=[common], help="answer INVITEs with a chosen code")
    s.add_argument("--code", default="200", help="final reply code, or none")
    s.add_argument("--ring", type=float, default=0, help="seconds of 180 before the final reply")
    s.add_argument("--contact", default="sip:+442071234567@192.0.2.1", help="Contact for a 3xx")
    s.set_defaults(func=answer)

    s = sub.add_parser("call", parents=[common], help="place one call")
    s.add_argument("--sbc", required=True, help="the SBC's SIP address:port")
    s.add_argument("--to", required=True, help="number (Request-URI user part)")
    s.add_argument("--from-user", default="1001", help="From user part")
    s.add_argument("--scheme", default="sip", choices=["sip", "sips", "tel"], help="Request-URI scheme")
    s.add_argument("--method", default="INVITE", choices=["INVITE", "MESSAGE"], help="request method")
    s.add_argument("--cancel-after", type=float, help="CANCEL this many seconds after the first reply")
    s.add_argument("--refer", help="after answer, REFER the far end to this number")
    s.add_argument("--hold", type=float, default=2, help="seconds to stay in the call")
    s.add_argument("--expect", type=int, help="final reply code that counts as a pass")
    s.set_defaults(func=call)

    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
