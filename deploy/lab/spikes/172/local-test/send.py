"""Sends one OPTIONS over UDP to the test Kamailio (RES-SBC-0012).

usage: send.py CALL-ID [--wait] [HEADER ...], e.g. send.py C1 X-Any-Port:1
--wait prints the reply's status line (or "no reply" after 3 s).
"""

import socket
import sys
import uuid

args = sys.argv[1:]
call_id = args.pop(0)
wait = "--wait" in args
headers = "".join(h + "\r\n" for h in args if h != "--wait")
msg = (
    "OPTIONS sip:x@127.0.1.40 SIP/2.0\r\n"
    f"Via: SIP/2.0/UDP 127.0.1.50:5091;branch=z9hG4bK{uuid.uuid4().hex}\r\n"
    "Max-Forwards: 10\r\nFrom: <sip:t@127.0.1.50>;tag=1\r\nTo: <sip:x@127.0.1.40>\r\n"
    f"Call-ID: {call_id}\r\nCSeq: 1 OPTIONS\r\n{headers}Content-Length: 0\r\n\r\n"
)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.1.50", 5091 if wait else 0))
sock.settimeout(3)
sock.sendto(msg.encode(), ("127.0.1.31", 5090))
if wait:
    try:
        print(f"{call_id}: {sock.recv(65535).split(b'\r\n')[0].decode()}")
    except TimeoutError:
        print(f"{call_id}: no reply")
