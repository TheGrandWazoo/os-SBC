"""Tests for tests/sip_responder.py, the stand-in PBX and carrier used by
the CI service test: replies name the responder and the request's source."""

from __future__ import annotations

import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

RESPONDER = Path(__file__).resolve().parent / "sip_responder.py"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def responder() -> Iterator[int]:
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(RESPONDER), f"pbx=127.0.0.1:{port}"],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    assert "listening" in proc.stdout.readline()
    yield port
    proc.kill()
    proc.wait(5)


def ask(port: int, method: str, extra: str = "", to: str = "sip:x@example.com") -> tuple[str, int, str]:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        s.settimeout(3)
        lport = s.getsockname()[1]
        s.sendto((f"{method} sip:x@127.0.0.1:{port} SIP/2.0\r\n"
                  f"Via: SIP/2.0/UDP 127.0.0.1:{lport};branch=z9hG4bK1\r\n"
                  f"From: <sip:a@example.com>;tag=1\r\nTo: <{to}>\r\n"
                  f"Call-ID: c1\r\nCSeq: 1 {method}\r\n{extra}Content-Length: 0\r\n\r\n").encode(),
                 ("127.0.0.1", port))
        return s.recv(4096).decode(), lport, method


@pytest.mark.parametrize(("method", "status"), [("OPTIONS", "200 OK"), ("INVITE", "486 Busy"), ("BYE", "200 OK")])
def test_reply_names_responder_and_source(responder: int, method: str, status: str) -> None:
    reply, lport, _ = ask(responder, method)
    first = reply.split("\r\n", 1)[0]
    assert first == f"SIP/2.0 {status} pbx from 127.0.0.1:{lport}"
    assert "To: <sip:x@example.com>;tag=responder\r\n" in reply
    assert f"CSeq: 1 {method}\r\n" in reply
    assert "Call-ID: c1\r\n" in reply


def test_ack_is_not_answered(responder: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s, pytest.raises(TimeoutError):
        s.settimeout(0.5)
        s.sendto(b"ACK sip:x@127.0.0.1 SIP/2.0\r\nContent-Length: 0\r\n\r\n", ("127.0.0.1", responder))
        s.recv(4096)


def test_register_reply_lists_the_contacts(responder: int) -> None:
    reply, _, _ = ask(responder, "REGISTER", "Contact: <sip:x@192.0.2.1;alias=a>;expires=60\r\nm: <sip:y@192.0.2.2>\r\n")
    assert "Contact: <sip:x@192.0.2.1;alias=a>;expires=60\r\nm: <sip:y@192.0.2.2>\r\n" in reply


def test_options_reply_has_no_contacts(responder: int) -> None:
    reply, _, _ = ask(responder, "OPTIONS", "Contact: <sip:x@192.0.2.1>\r\n")
    assert "Contact:" not in reply


AUTH = 'Authorization: Digest username="1001", realm="ci", nonce="n1", response="bad"\r\n'


@pytest.mark.parametrize("method", ["REGISTER", "INVITE"])
def test_credentials_get_401_like_a_wrong_password(responder: int, method: str) -> None:
    reply, lport, _ = ask(responder, method, AUTH)
    assert reply.startswith(f"SIP/2.0 401 Unauthorized pbx from 127.0.0.1:{lport}\r\n")
    assert 'WWW-Authenticate: Digest realm="ci", nonce="n1", algorithm=MD5\r\n' in reply


def test_stale_username_gets_stale_true(responder: int) -> None:
    reply, _, _ = ask(responder, "REGISTER", 'Proxy-Authorization: Digest username="stale"\r\n')
    assert reply.startswith("SIP/2.0 401 Unauthorized stale ")
    assert "algorithm=MD5, stale=true\r\n" in reply


def test_register_to_challenge_gets_a_first_challenge(responder: int) -> None:
    reply, _, _ = ask(responder, "REGISTER", to="sip:challenge@example.com")
    assert reply.startswith("SIP/2.0 401 Unauthorized challenge ")
    assert "WWW-Authenticate:" in reply


def test_register_to_forbidden_gets_403(responder: int) -> None:
    reply, _, _ = ask(responder, "REGISTER", to="sip:forbidden@example.com")
    assert reply.startswith("SIP/2.0 403 Forbidden ")
    assert "WWW-Authenticate:" not in reply


def test_invite_to_challenge_is_still_busy(responder: int) -> None:
    reply, _, _ = ask(responder, "INVITE", to="sip:challenge@example.com")
    assert reply.startswith("SIP/2.0 486 Busy ")


def test_invite_to_ring_user_only_rings(responder: int) -> None:
    reply, lport, _ = ask(responder, "INVITE", to="sip:ring1@example.com")
    assert reply.split("\r\n", 1)[0] == f"SIP/2.0 180 Ringing pbx from 127.0.0.1:{lport}"


def test_invite_to_redirect_user_gets_302_with_contact(responder: int) -> None:
    reply, _, _ = ask(responder, "INVITE", to="sip:redirect@example.com")
    assert reply.startswith("SIP/2.0 302 Moved")
    assert "Contact: <sip:+18765550100@203.0.113.9>\r\n" in reply



def test_reinvite_to_glare_user_gets_491(responder: int) -> None:
    reply, lport, _ = ask(responder, "INVITE", to="sip:glare@example.com>;tag=far")
    assert reply.split("\r\n", 1)[0] == f"SIP/2.0 491 Request Pending pbx from 127.0.0.1:{lport}"


def test_first_invite_to_glare_user_is_answered_as_any_other() -> None:
    proc, port = start("--answer")
    try:
        reply, _, _ = ask(port, "INVITE", to="sip:glare@example.com")
    finally:
        proc.kill()
        proc.wait(5)
    assert reply.startswith("SIP/2.0 200 OK ")

# --- Topology hiding (I-SEC-2): --answer, --pbx, --dump ----------------------


def start(*flags: str) -> tuple[subprocess.Popen[str], int]:
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(RESPONDER), *flags, f"pbx=127.0.0.1:{port}"],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    assert "listening" in proc.stdout.readline()
    return proc, port


def test_answer_gives_200_with_contact_and_sdp() -> None:
    proc, port = start("--answer")
    try:
        reply, _, _ = ask(port, "INVITE")
    finally:
        proc.kill()
        proc.wait(5)
    head, _, body = reply.partition("\r\n\r\n")
    assert head.startswith("SIP/2.0 200 OK pbx from 127.0.0.1:")
    assert f"Contact: <sip:pbx@127.0.0.1:{port}>" in head
    assert "Content-Type: application/sdp" in head
    assert f"Content-Length: {len(body)}" in head
    assert "s=pbx\r\n" in body and "c=IN IP4 127.0.0.1\r\n" in body
    assert "Server:" not in head


def test_answer_leaves_the_other_rules_alone() -> None:
    proc, port = start("--answer")
    try:
        ring, _, _ = ask(port, "INVITE", to="sip:ring1@example.com")
        bye, _, _ = ask(port, "BYE")
    finally:
        proc.kill()
        proc.wait(5)
    assert ring.startswith("SIP/2.0 180 Ringing ")
    assert bye.startswith("SIP/2.0 200 OK ") and "Content-Length: 0\r\n\r\n" in bye


def test_pbx_replies_name_the_pbx() -> None:
    proc, port = start("--answer", "--pbx")
    try:
        invite, _, _ = ask(port, "INVITE")
        options, _, _ = ask(port, "OPTIONS")
    finally:
        proc.kill()
        proc.wait(5)
    for reply in (invite, options):
        assert "Server: FPBX-17.0.35(22.12.0)\r\n" in reply
        assert "User-Agent: FPBX-17.0.35(22.12.0)\r\n" in reply
        # ADR-SBC-0019: identity headers with internal hosts, one bare.
        assert 'P-Asserted-Identity: "Lab test" <sip:7999@10.20.30.42>\r\n' in reply
        assert "P-Preferred-Identity: sip:7999@pbx.local\r\n" in reply
    assert "s=Asterisk\r\n" in invite


def test_dump_prints_the_whole_message() -> None:
    proc, port = start("--dump")
    try:
        ask(port, "OPTIONS", "User-Agent: probe\r\n")
    finally:
        proc.kill()
        out, _ = proc.communicate(timeout=5)
    assert "pbx got OPTIONS sip:x@127.0.0.1:" in out
    assert "  | User-Agent: probe\n" in out
    assert "  | Call-ID: c1\n" in out


def test_unknown_option_is_refused() -> None:
    done = subprocess.run([sys.executable, str(RESPONDER), "--nope", "pbx=127.0.0.1:1"],
                          check=False, capture_output=True, text=True, timeout=10)
    assert done.returncode == 2 and "unknown option --nope" in done.stderr
