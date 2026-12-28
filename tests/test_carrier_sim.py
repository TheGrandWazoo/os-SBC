"""Tests for deploy/lab/carriers/carrier_sim.py, the lab carrier simulator
(#48, #58): SIP and SDP helpers, phase verdicts, and a loopback call in
which the PBX stub calls the carrier directly while media moves at 183, 200
and a re-INVITE."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1] / "deploy" / "lab" / "carriers" / "carrier_sim.py"
spec = importlib.util.spec_from_file_location("carrier_sim", SIM)
assert spec and spec.loader
cs = importlib.util.module_from_spec(spec)
sys.modules["carrier_sim"] = cs
spec.loader.exec_module(cs)

INVITE = (
    "INVITE sip:15550100@198.51.100.10:5060 SIP/2.0\r\n"
    "Via: SIP/2.0/UDP 198.51.100.1:5060;branch=z9hG4bKa;rport=5060;received=198.51.100.1\r\n"
    "Via: SIP/2.0/UDP 192.168.202.20:5090;branch=z9hG4bKb\r\n"
    "Record-Route: <sip:198.51.100.1;lr;r2=on>, <sip:192.168.202.1;lr;r2=on>\r\n"
    "f: <sip:pbx@192.168.202.20>;tag=abc\r\n"
    "t: <sip:15550100@192.168.202.1>\r\n"
    "i: call-1\r\n"
    "CSeq: 1 INVITE\r\n"
    "m: <sip:pbx@192.168.202.20:5090>\r\n"
    "Content-Length: 0\r\n\r\n"
    "v=0\r\no=x 1 1 IN IP4 198.51.100.1\r\ns=-\r\nc=IN IP4 198.51.100.1\r\nt=0 0\r\n"
    "m=audio 13582 RTP/AVP 0\r\n"
)


def test_parse_compact_headers_and_lists() -> None:
    m = cs.parse(INVITE.encode())
    assert m.is_request and m.method == "INVITE"
    assert m.get("call-id") == "call-1"
    assert cs.tag_of(m.get("from")) == "abc"
    assert cs.tag_of(m.get("to")) == ""
    assert m.all("record-route") == ["<sip:198.51.100.1;lr;r2=on>", "<sip:192.168.202.1;lr;r2=on>"]
    assert len(m.all("via")) == 2
    assert cs.sdp_media(m.body) == ("198.51.100.1", 13582)


def test_sdp_media_level_connection_wins() -> None:
    body = "v=0\r\nc=IN IP4 203.0.113.1\r\nm=audio 4000 RTP/AVP 0\r\nc=IN IP4 203.0.113.2\r\n"
    assert cs.sdp_media(body) == ("203.0.113.2", 4000)
    with pytest.raises(ValueError):
        cs.sdp_media("v=0\r\nm=video 5000 RTP/AVP 96\r\n")


def test_response_copies_dialog_headers_and_adds_tag() -> None:
    req = cs.parse(INVITE.encode())
    r = cs.parse(cs.response(req, "183 Session Progress", "sip:carrier@198.51.100.10:5060", "t1",
                             cs.sdp("198.51.100.13", 30000, 1)))
    assert r.status == 183 and r.method == "INVITE"
    assert cs.tag_of(r.get("to")) == "t1"
    assert len(r.all("via")) == 2 and len(r.all("record-route")) == 2
    assert cs.sdp_media(r.body) == ("198.51.100.13", 30000)
    assert int(r.get("content-length")) == len(r.body.encode())


def test_via_target_uses_received_and_rport() -> None:
    assert cs.via_target(cs.parse(INVITE.encode())) == ("198.51.100.1", 5060)


def test_dialog_next_hop_follows_loose_route() -> None:
    d = cs.Dialog("c", "<sip:a@x>;tag=1", "<sip:b@y>;tag=2", "sip:a@198.51.100.10",
                  "sip:pbx@192.168.202.20:5090", ["<sip:198.51.100.1;lr>"], ("198.51.100.10", 5060))
    assert d.next_hop() == ("198.51.100.1", 5060)
    req = cs.parse(d.request("BYE"))
    assert req.first == "BYE sip:pbx@192.168.202.20:5090 SIP/2.0"
    assert req.get("cseq") == "2 BYE" and req.get("route") == "<sip:198.51.100.1;lr>"
    d.route_set = []
    assert d.next_hop() == ("192.168.202.20", 5090)


def test_phase_verdict() -> None:
    ok = cs.Phase("p", "b", ["a"], {"a": (0, 3), "b": (100, 90)})
    assert ok.verdict()[0]
    one_way = cs.Phase("p", "b", [], {"b": (100, 0)})
    assert not one_way.verdict()[0]
    stuck = cs.Phase("p", "b", ["a"], {"a": (0, 40), "b": (100, 90)})
    assert not stuck.verdict()[0]
    assert cs.Phase("p", None).verdict()[0]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs 127.0.0.x aliases (Linux)")
def test_loopback_call_media_moves() -> None:
    carrier = subprocess.Popen(
        [sys.executable, str(SIM), "carrier-answer", "--listen", "127.0.0.10:25060",
         "--early", "127.0.0.13", "--answer", "127.0.0.14", "--reinvite", "127.0.0.15",
         "--phase", "0.6", "--timeout", "10"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        pbx = subprocess.run(
            [sys.executable, str(SIM), "pbx-call", "--listen", "127.0.0.20:25090",
             "--sbc", "127.0.0.10:25060", "--duration", "10", "--timeout", "10"],
            check=False, capture_output=True, text=True, timeout=20)
        out, _ = carrier.communicate(timeout=20)
    finally:
        carrier.kill()
    assert pbx.returncode == 0, pbx.stdout + pbx.stderr
    assert carrier.returncode == 0, out
    assert out.count("PASS") == 3


# --- digest authentication and NAT port changes (#67) -----------------------

def test_digest_matches_rfc2617_example(monkeypatch: pytest.MonkeyPatch) -> None:
    # RFC 2617 section 3.5: Mufasa / "Circle Of Life", qop=auth, cnonce 0a4f113b.
    monkeypatch.setattr(cs.random, "getrandbits", lambda n: 0x0A4F113B)
    challenge = ('Digest realm="testrealm@host.com", qop="auth,auth-int", '
                 'nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093", opaque="5ccc069c403ebaf9f0171e9517f40e41"')
    value = cs.digest(challenge, "GET", "/dir/index.html", "Mufasa", "Circle Of Life")
    assert 'response="6629fae49393a05397450978507c4ef1"' in value
    assert "qop=auth" in value and "nc=00000001" in value and 'cnonce="0a4f113b"' in value
    assert 'opaque="5ccc069c403ebaf9f0171e9517f40e41"' in value


def test_digest_without_qop() -> None:
    value = cs.digest('Digest realm="r", nonce="n"', "INVITE", "sip:7000@x", "1001", "s")
    ha1 = cs.hashlib.md5(b"1001:r:s").hexdigest()
    ha2 = cs.hashlib.md5(b"INVITE:sip:7000@x").hexdigest()
    assert f'response="{cs.hashlib.md5(f"{ha1}:n:{ha2}".encode()).hexdigest()}"' in value
    assert "qop" not in value


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs 127.0.0.x aliases (Linux)")
def test_place_call_answers_a_challenge_once() -> None:
    import socket
    import threading

    pbx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    pbx.bind(("127.0.0.30", 25260))
    pbx.settimeout(5)
    seen: list[cs.Msg] = []

    def serve() -> None:
        for _ in range(3):                       # INVITE, ACK, INVITE with credentials
            data, src = pbx.recvfrom(65535)
            m = cs.parse(data, src)
            seen.append(m)
            if m.method != "INVITE":
                continue
            if not m.get("authorization"):
                challenge = cs.response(m, "401 Unauthorized", to_tag="p1").replace(
                    b"Content-Length", b'WWW-Authenticate: Digest realm="lab", nonce="n1", qop="auth"\r\n'
                    b"Content-Length", 1)
                pbx.sendto(challenge, src)
            else:
                pbx.sendto(cs.response(m, "486 Busy Here", to_tag="p2"), src)

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    eng = cs.Engine(("127.0.0.31", 25261))
    dlg = cs.Dialog("c1@sim", "<sip:1001@127.0.0.30>;tag=a", "<sip:7000@127.0.0.30>",
                    "sip:1001@127.0.0.31:25261", "sip:7000@127.0.0.30:25260", [], eng.listen, cseq=1)
    offer = cs.sdp("127.0.0.31", 30000, 1)
    pad = [("X-Pad", "0" * 20)]                 # --pad (#152) survives the retry
    final = cs.place_call(eng, dlg, dlg.request("INVITE", offer, cseq=1, extra=pad), ("127.0.0.30", 25260), 5,
                          auth=("1001", "secret"), body=offer, extra=pad)
    t.join(5)
    assert final is None                        # 486 after the credentials
    first, ack, second = seen
    assert first.get("cseq") == "1 INVITE" and not first.get("authorization")
    assert ack.method == "ACK" and ack.get("cseq") == "1 ACK"
    assert ack.get("via") == first.get("via")   # same transaction as the challenged INVITE
    assert cs.tag_of(ack.get("to")) == "p1"
    assert second.get("cseq") == "2 INVITE" and "o=sim" in second.body
    assert first.get("x-pad") == second.get("x-pad") == "0" * 20
    auth = second.get("authorization")
    p = dict(cs.re.findall(r'(\w+)="?([^",]*)"?', auth.split(None, 1)[1]))
    ha1 = cs.hashlib.md5(b"1001:lab:secret").hexdigest()
    ha2 = cs.hashlib.md5(f"INVITE:{p['uri']}".encode()).hexdigest()
    want = cs.hashlib.md5(f"{ha1}:n1:{p['nc']}:{p['cnonce']}:auth:{ha2}".encode()).hexdigest()
    assert p["response"] == want and p["uri"] == "sip:7000@127.0.0.30:25260"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs 127.0.0.x aliases (Linux)")
def test_place_call_ignores_a_retransmitted_challenge() -> None:
    """RES-SBC-0007: a second copy of the 401 (a retransmission) must not be
    taken as the reply to the INVITE with credentials, or the credentials are
    never sent (the cause of RES-SBC-0006 F-15)."""
    import socket
    import threading

    pbx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    pbx.bind(("127.0.0.32", 25262))
    pbx.settimeout(5)
    seen: list[cs.Msg] = []

    def serve() -> None:
        while True:
            try:
                data, src = pbx.recvfrom(65535)
            except OSError:
                return
            m = cs.parse(data, src)
            seen.append(m)
            if m.method != "INVITE":
                continue
            if not m.get("authorization"):
                challenge = cs.response(m, "401 Unauthorized", to_tag="p1").replace(
                    b"Content-Length", b'WWW-Authenticate: Digest realm="lab", nonce="n1"\r\n'
                    b"Content-Length", 1)
                pbx.sendto(challenge, src)
                pbx.sendto(challenge, src)       # retransmitted before the ACK arrives
            else:
                pbx.sendto(cs.response(m, "486 Busy Here", to_tag="p2"), src)
                return

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    eng = cs.Engine(("127.0.0.33", 25263))
    dlg = cs.Dialog("c2@sim", "<sip:1001@127.0.0.32>;tag=a", "<sip:7000@127.0.0.32>",
                    "sip:1001@127.0.0.33:25263", "sip:7000@127.0.0.32:25262", [], eng.listen, cseq=1)
    offer = cs.sdp("127.0.0.33", 30000, 1)
    final = cs.place_call(eng, dlg, dlg.request("INVITE", offer, cseq=1), ("127.0.0.32", 25262), 5,
                          auth=("1001", "secret"), body=offer)
    t.join(5)
    pbx.close()
    assert final is None
    assert [m.get("cseq") for m in seen if m.method == "INVITE" and m.get("authorization")] == ["2 INVITE"]


def test_user_needs_a_secret_file() -> None:
    with pytest.raises(SystemExit):
        cs.main(["carrier-call", "--listen", "127.0.0.1:1", "--sbc", "127.0.0.1:2",
                 "--sdp", "127.0.0.1", "--user", "1001"])
