"""TCP sink for the #172 spike: prints each connection's source address
and the Call-ID of every request on it (RES-SBC-0012). With --reply it
answers each request with 486, and it closes its side when the peer does,
so the side that closed first ends in TIME_WAIT."""

import socket
import sys
import threading

REPLY = "--reply" in sys.argv[1:]

server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.1.40", 5099))
server.listen()


def serve(conn: socket.socket, peer: tuple[str, int]) -> None:
    print(f"conn from {peer[0]}:{peer[1]}", flush=True)
    while data := conn.recv(65535):
        for line in data.decode(errors="replace").split("\r\n"):
            if line.startswith("Call-ID"):
                print(f"  {line} via {peer[0]}:{peer[1]}", flush=True)
                if REPLY:
                    conn.sendall(b"SIP/2.0 486 Busy Here\r\n" + data.split(b"\r\n", 1)[1])
    conn.close()
    print(f"closed {peer[0]}:{peer[1]}", flush=True)


while True:
    conn, peer = server.accept()
    threading.Thread(target=serve, args=(conn, peer), daemon=True).start()
