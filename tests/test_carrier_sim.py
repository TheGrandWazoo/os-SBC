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
