"""Spike #92: send one command to rtpproxy's control socket and print the reply."""
import os
import socket
import sys

cmd = sys.argv[1] if len(sys.argv) > 1 else "I"
cookie = f"sbc{os.getpid()}"
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(2)
s.sendto(f"{cookie} {cmd}".encode(), ("127.0.0.1", 7722))
try:
    data = s.recv(65535).decode(errors="replace")
except TimeoutError:
    data = "TIMEOUT"
print(repr(data))
