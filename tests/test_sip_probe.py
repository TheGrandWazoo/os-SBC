"""Tests for tests/sip_probe.py: source address selection and a round trip
against a tiny local UDP responder (no Kamailio needed)."""

from __future__ import annotations

import importlib.util
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

PROBE = Path(__file__).resolve().parent / "sip_probe.py"
spec = importlib.util.spec_from_file_location("sip_probe", PROBE)
sip_probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sip_probe)


class Responder:
    """Answers one SIP request on 127.0.0.1 with fixed status lines, in order."""

    def __init__(self, *statuses: str) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(5)
        self.port = self.sock.getsockname()[1]
        self.statuses = statuses or ("200 OK",)
        self.request = ""
        self.peer: tuple[str, int] | None = None
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        try:
            data, self.peer = self.sock.recvfrom(4096)
        except TimeoutError:
            return
        self.request = data.decode()
        for status in self.statuses:
            self.sock.sendto(f"SIP/2.0 {status}\r\nContent-Length: 0\r\n\r\n".encode(), self.peer)

    def close(self) -> None:
        self.thread.join(5)
        self.sock.close()


def probe(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(PROBE), *args],
                          capture_output=True, text=True, check=False, timeout=15)


def test_loopback_target_uses_127_0_0_1() -> None:
    assert sip_probe.source_address("127.0.0.3", 5070) == "127.0.0.1"


def test_remote_target_uses_a_routable_source() -> None:
    # TEST-NET-1: never answered, but the route lookup still picks a source.
    try:
        addr = sip_probe.source_address("192.0.2.1", 5060)
    except OSError:
        pytest.skip("no IPv4 route on this machine")
    assert not addr.startswith("127.")


@pytest.mark.parametrize(("value", "expected"), [
    ("198.51.100.11", ("198.51.100.11", 0)),
    ("198.51.100.11:5070", ("198.51.100.11", 5070)),
])
def test_parse_bind(value: str, expected: tuple[str, int]) -> None:
    assert sip_probe.parse_bind(value) == expected


def test_round_trip_expected_status_passes() -> None:
    r = Responder("200 OK")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--expect", "200")
    r.close()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OPTIONS -> SIP/2.0 200 OK" in result.stdout
    assert r.request.startswith(f"OPTIONS sip:127.0.0.1:{r.port} SIP/2.0\r\n")


def test_round_trip_other_status_fails() -> None:
    r = Responder("503 Service Unavailable")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--method", "INVITE", "--expect", "200")
    r.close()
    assert result.returncode == 1
    assert "INVITE -> SIP/2.0 503" in result.stdout


def test_bind_sets_source_and_headers() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    r = Responder()
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--expect", "200",
                   "--bind", f"127.0.0.1:{port}")
    r.close()
    assert result.returncode == 0, result.stdout + result.stderr
    assert r.peer == ("127.0.0.1", port)
    assert f"Via: SIP/2.0/UDP 127.0.0.1:{port};" in r.request
    assert f"Contact: <sip:probe@127.0.0.1:{port}>" in r.request


def test_no_reply_fails() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        result = probe("--host", "127.0.0.1", "--port", str(port), "--expect", "200", "--timeout", "0.5")
    assert result.returncode == 1
    assert "no reply" in result.stdout


def test_provisional_replies_are_skipped() -> None:
    r = Responder("100 Trying", "180 Ringing", "486 Busy Here")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--method", "INVITE", "--expect", "486")
    r.close()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "INVITE -> SIP/2.0 486 Busy Here" in result.stdout
    assert "100" not in result.stdout


def test_expect_provisional_takes_the_first_reply() -> None:
    r = Responder("100 Trying", "486 Busy Here")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--method", "INVITE", "--expect", "100")
    r.close()
    assert result.returncode == 0, result.stdout + result.stderr


def test_expect_none_passes_on_silence() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        result = probe("--host", "127.0.0.1", "--port", str(port), "--expect", "none", "--timeout", "0.5")
    assert result.returncode == 0, result.stdout + result.stderr


def test_expect_none_fails_on_a_reply() -> None:
    r = Responder("200 OK")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--expect", "none")
    r.close()
    assert result.returncode == 1


def test_contacts_and_show() -> None:
    r = Responder("200 OK\r\nContact: <sip:a@192.0.2.1>;expires=60\r\nServer: x")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--method", "REGISTER", "--expect", "200",
                   "--contact", "<sip:a@10.0.0.5:5070>;expires=60", "--contact", "*", "--show", "contact")
    r.close()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Contact: <sip:a@10.0.0.5:5070>;expires=60\r\nContact: *\r\n" in r.request
    assert "Contact: <sip:a@192.0.2.1>;expires=60" in result.stdout
    assert "Server" not in result.stdout


def test_extra_headers() -> None:
    r = Responder("401 Unauthorized")
    result = probe("--host", "127.0.0.1", "--port", str(r.port), "--method", "REGISTER", "--expect", "401",
                   "--header", 'Authorization: Digest username="1001", response="x"', "--header", "X-Test: 1")
    r.close()
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'Authorization: Digest username="1001", response="x"\r\nX-Test: 1\r\n' in r.request


def test_tcp_reads_several_replies_in_one_segment() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(5)
    port = srv.getsockname()[1]
    got: dict[str, str] = {}

    def serve() -> None:
        conn, _ = srv.accept()
        with conn:
            got["request"] = conn.recv(4096).decode()
            conn.sendall(b"SIP/2.0 100 Trying\r\nContent-Length: 0\r\n\r\n"
                         b"SIP/2.0 486 Busy Here\r\nContent-Length: 0\r\n\r\n")

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    result = probe("--host", "127.0.0.1", "--port", str(port), "--method", "INVITE", "--expect", "486", "--tcp")
    t.join(5)
    srv.close()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Via: SIP/2.0/TCP 127.0.0.1:" in got["request"]


class AckWatcher:
    """Answers an INVITE with 486 and To tag, then records the ACK; if asked,
    retransmits the 486 afterwards, as an SBC that never absorbed it would."""

    def __init__(self, retransmit: bool) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(5)
        self.port = self.sock.getsockname()[1]
        self.retransmit = retransmit
        self.invite = ""
        self.ack = ""
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        try:
            data, peer = self.sock.recvfrom(4096)
        except TimeoutError:
            return
        self.invite = data.decode()
        busy = b"SIP/2.0 486 Busy\r\nTo: <sip:100@x>;tag=uas1\r\nContent-Length: 0\r\n\r\n"
        self.sock.sendto(busy, peer)
        try:
            self.ack = self.sock.recvfrom(4096)[0].decode()
        except TimeoutError:
            return
        if self.retransmit:
            self.sock.sendto(busy, peer)

    def close(self) -> None:
        self.thread.join(5)
        self.sock.close()


@pytest.mark.parametrize("retransmit, code", [(False, 0), (True, 1)])
def test_ack_with_a_preloaded_route(retransmit: bool, code: int) -> None:
    w = AckWatcher(retransmit)
    result = probe("--host", "127.0.0.1", "--port", str(w.port), "--method", "INVITE",
                   "--uri", "sip:*43@voip.example.com", "--expect", "486",
                   "--ack-route", "<sip:127.0.0.1;lr>", "--ack-wait", "1")
    w.close()
    assert result.returncode == code, result.stdout + result.stderr
    lines = w.ack.split("\r\n")
    assert lines[0] == "ACK sip:*43@voip.example.com SIP/2.0"
    assert "Route: <sip:127.0.0.1;lr>" in lines
    assert "To: <sip:100@x>;tag=uas1" in lines
    assert "CSeq: 1 ACK" in lines
    via = next(line for line in w.invite.split("\r\n") if line.startswith("Via:"))
    assert via in lines  # same branch, so tm can match it (RFC 3261 17.1.1.3)
    assert ("absorbed" in result.stdout) is (not retransmit)


# --- Topology hiding (I-SEC-2): --from-host, --sdp, --dump, --dialog ---------

RESPONDER = PROBE.parent / "sip_responder.py"


def test_reply_headers_splits_entries_and_stops_at_the_body() -> None:
    reply = ("SIP/2.0 200 OK\r\nRecord-Route: <sip:a;lr>, <sip:b;lr>\r\nRecord-Route: <sip:c;lr>\r\n"
             "m: <sip:x@192.0.2.1>\r\n\r\nRecord-Route: <sip:body>\r\n")
    assert sip_probe.reply_headers(reply, ("record-route",)) == ["<sip:a;lr>", "<sip:b;lr>", "<sip:c;lr>"]
    assert sip_probe.reply_headers(reply, ("contact", "m")) == ["<sip:x@192.0.2.1>"]


def test_sdp_offer_and_dialog_against_the_responder() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    far = subprocess.Popen([sys.executable, str(RESPONDER), "--answer", "--dump", f"far=127.0.0.1:{port}"],
                           stdout=subprocess.PIPE, text=True)
    assert far.stdout is not None and "listening" in far.stdout.readline()
    try:
        done = probe("--host", "127.0.0.1", "--port", str(port), "--method", "INVITE", "--expect", "200",
                     "--sdp", "Asterisk", "--from-host", "10.1.2.3", "--dialog", "--dump")
    finally:
        far.kill()
        far_out, _ = far.communicate(timeout=5)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "INVITE -> SIP/2.0 200 OK far from 127.0.0.1:" in done.stdout
    assert "  | s=far" in done.stdout
    assert "BYE -> SIP/2.0 200 OK far from" in done.stdout
    assert "  | s=Asterisk" in far_out and "  | Content-Type: application/sdp" in far_out
    assert f"far got ACK sip:far@127.0.0.1:{port} SIP/2.0" in far_out
    assert f"far got BYE sip:far@127.0.0.1:{port} SIP/2.0" in far_out
    assert far_out.count("  | From: <sip:probe@10.1.2.3>;tag=") == 3


def test_dialog_fails_without_a_contact() -> None:
    r = Responder("200 OK")
    try:
        done = probe("--host", "127.0.0.1", "--port", str(r.port), "--method", "INVITE",
                     "--expect", "200", "--dialog")
    finally:
        r.close()
    assert done.returncode == 1 and "BYE -> not sent" in done.stdout


@pytest.mark.parametrize(("expect", "rc"), [("491", 0), ("200", 1)])
def test_reinvite_between_ack_and_bye(expect: str, rc: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    far = subprocess.Popen([sys.executable, str(RESPONDER), "--answer", "--dump", f"far=127.0.0.1:{port}"],
                           stdout=subprocess.PIPE, text=True)
    assert far.stdout is not None and "listening" in far.stdout.readline()
    try:
        done = probe("--host", "127.0.0.1", "--port", str(port), "--method", "INVITE", "--expect", "200",
                     "--to", "sip:glare@127.0.0.1", "--sdp", "carrier", "--dialog",
                     "--reinvite", expect, "--linger", "0.2")
    finally:
        far.kill()
        far_out, _ = far.communicate(timeout=5)
    assert done.returncode == rc, done.stdout + done.stderr
    assert "re-INVITE -> SIP/2.0 491 Request Pending far from" in done.stdout
    if rc:
        assert "BYE ->" not in done.stdout
        return
    assert "BYE -> SIP/2.0 200 OK far from" in done.stdout
    # The re-INVITE carries the offer and is ACKed hop by hop on its branch.
    assert "  | CSeq: 2 INVITE" in far_out and "  | CSeq: 2 ACK" in far_out and "  | CSeq: 3 BYE" in far_out
    messages = far_out.split("far got ")
    reinvite = next(m for m in messages if "  | CSeq: 2 INVITE" in m)
    ack = next(m for m in messages if "  | CSeq: 2 ACK" in m)
    branch = reinvite.split("branch=", 1)[1].split(";", 1)[0]
    assert f"branch={branch};" in ack
    assert "  | m=audio 20000 RTP/AVP 0" in reinvite
