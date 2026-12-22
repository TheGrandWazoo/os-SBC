"""Spike #92 follow-up: one JSON-RPC call over Kamailio's jsonrpcs FIFO."""
import json
import os
import pwd
import secrets
import sys
import time

FIFO = "/var/run/kamailio/kamailio_rpc.fifo"
DIR = "/var/run/kamailio"

name = f"sbc_live_{secrets.token_hex(8)}"
path = os.path.join(DIR, name)
os.mkfifo(path, 0o600)
pw = pwd.getpwnam("kamailio")
os.chown(path, pw.pw_uid, pw.pw_gid)
try:
    req = {"jsonrpc": "2.0", "method": sys.argv[1], "params": sys.argv[2:], "reply_name": name, "id": 1}
    fd = os.open(FIFO, os.O_WRONLY | os.O_NONBLOCK)
    os.write(fd, (json.dumps(req) + "\n").encode())
    os.close(fd)
    t = time.monotonic()
    rfd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    import select
    data = b""
    deadline = t + 3
    seen_writer = False
    while time.monotonic() < deadline:
        r, _, _ = select.select([rfd], [], [], 0.2)
        if not r:
            continue
        chunk = os.read(rfd, 65536)
        if chunk:
            data += chunk
            seen_writer = True
            continue
        if seen_writer:
            break
        time.sleep(0.02)
    else:
        print("timeout", len(data)); os.close(rfd); sys.exit(1)
    os.close(rfd)
    r = json.loads(data)
    print(len(data), "ok" if "result" in r else r, round(time.monotonic() - t, 3))
finally:
    os.unlink(path)
