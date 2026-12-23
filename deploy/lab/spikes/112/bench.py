#!/usr/bin/env python3
"""Spike #112: time N tmrec_match() calls inside the spike Kamailio."""
import socket
import sys
import uuid

n = int(sys.argv[1])
rule = "20200106T080000|PT10H|weekly|||MO,TU,WE,TH,FR"
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(30)
s.connect(("127.0.0.1", 5099)); a, p = s.getsockname()
msg = (f"OPTIONS sip:spike@127.0.0.1:5099 SIP/2.0\r\nVia: SIP/2.0/UDP {a}:{p};rport;branch=z9hG4bK{uuid.uuid4().hex[:10]}\r\n"
       f"Max-Forwards: 70\r\nFrom: <sip:b@x>;tag=1\r\nTo: <sip:s@x>\r\nCall-ID: {uuid.uuid4().hex}\r\nCSeq: 1 OPTIONS\r\n"
       f"X-Rule: {rule}\r\nX-T: 1798452000\r\nX-Bench: {n}\r\nContent-Length: 0\r\n\r\n")
s.send(msg.encode()); line = s.recv(65535).decode().split("\r\n")[0]
us = int(line.split(" ", 2)[2])
print(f"{n} matches: {us / 1e3:.1f} ms, {us / n:.2f} us each")
