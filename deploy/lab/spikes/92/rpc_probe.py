"""Spike #92: one JSON-RPC call to Kamailio's jsonrpcs datagram socket."""
import json
import os
import pwd
import shutil
import socket
import sys
import tempfile

SERVER = "/var/run/kamailio/kamailio_rpc.sock"

def call(method, params=None, base=None, mode=None):
    d = tempfile.mkdtemp(prefix="sbc-live-", dir=base)
    if mode is not None:
        os.chmod(d, mode)
    if os.environ.get("CHOWN"):
        pw = pwd.getpwnam("kamailio")
        os.chown(d, pw.pw_uid, pw.pw_gid)
    path = os.path.join(d, "reply.sock")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        s.bind(path)
        if mode is not None:
            os.chmod(path, 0o666)
        if os.environ.get("CHOWN"):
            os.chown(path, pw.pw_uid, pw.pw_gid)
            os.chmod(path, 0o600)
        s.settimeout(2)
        req = {"jsonrpc": "2.0", "method": method, "id": 1}
        if params:
            req["params"] = params
        s.sendto(json.dumps(req).encode(), SERVER)
        chunks = []
        while True:
            try:
                data = s.recv(65535)
            except TimeoutError:
                break
            chunks.append(data)
            try:
                return json.loads(b"".join(chunks))
            except ValueError:
                continue
        return {"error": "timeout", "received": len(b"".join(chunks))}
    finally:
        s.close()
        shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    base = os.environ.get("BASE") or None
    mode = int(os.environ["MODE"], 8) if os.environ.get("MODE") else None
    print(json.dumps(call(sys.argv[1], sys.argv[2:] or None, base, mode), indent=1))
