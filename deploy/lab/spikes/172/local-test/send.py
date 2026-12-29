"""Sends one OPTIONS over UDP to the test Kamailio (RES-SBC-0012).

usage: send.py CALL-ID [HEADER ...], e.g. send.py C1 X-Any-Port:1
"""

import socket
import sys
import uuid

call_id, extra = sys.argv[1], sys.argv[2:]
headers = "".join(h + "\r\n" for h in extra)
msg = (
    "OPTIONS sip:x@127.0.1.40 SIP/2.0\r\n"
    f"Via: SIP/2.0/UDP 127.0.1.50:5091;branch=z9hG4bK{uuid.uuid4().hex}\r\n"
    "Max-Forwards: 10\r\nFrom: <sip:t@127.0.1.50>;tag=1\r\nTo: <sip:x@127.0.1.40>\r\n"
    f"Call-ID: {call_id}\r\nCSeq: 1 OPTIONS\r\n{headers}Content-Length: 0\r\n\r\n"
)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.1.50", 0))
sock.sendto(msg.encode(), ("127.0.1.31", 5090))
