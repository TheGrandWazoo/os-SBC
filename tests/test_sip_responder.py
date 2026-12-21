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


def ask(port: int, method: str) -> tuple[str, int, str]:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        s.settimeout(3)
        lport = s.getsockname()[1]
        s.sendto((f"{method} sip:x@127.0.0.1:{port} SIP/2.0\r\n"
                  f"Via: SIP/2.0/UDP 127.0.0.1:{lport};branch=z9hG4bK1\r\n"
                  "From: <sip:a@example.com>;tag=1\r\nTo: <sip:x@example.com>\r\n"
                  f"Call-ID: c1\r\nCSeq: 1 {method}\r\nContent-Length: 0\r\n\r\n").encode(),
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
