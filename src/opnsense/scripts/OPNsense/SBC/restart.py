#!/usr/local/bin/python3

# Copyright (C) 2026 KSA Technologies, LLC
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
# AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
# OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

"""Restart the SBC after an upgrade once no calls are up: record, status or wait.

ADR-SBC-0016, DES-SBC-0001 section 2.1 (FR-SBC-SVC-0003).

record  setup.sh runs it before every start: it writes a fingerprint of what
        Kamailio and rtpproxy are about to load to /var/run/sbc/running.sha256.
status  configd's "sbc restart_status", for the pages: is the running SBC
        older than what is on disk (stale), and is a restart waiting for an
        idle moment (pending)?
wait    started by the package's +POST_INSTALL.post through daemon(8): once a
        minute, restart the SBC when it is stale and no calls are up.

It sends only the fixed read-only commands below to Kamailio and rtpproxy.
Its one action is "configctl sbc restart", after Kamailio has accepted the
new configuration (kamailio -c).
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import glob
import hashlib
import json
import os
import subprocess
import sys
import syslog
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live  # same directory; its rpc() and rtpproxy() talk to the daemons

RUN_DIR = "/var/run/sbc"
RUNNING = os.path.join(RUN_DIR, "running.sha256")
WAIT_PID = os.path.join(RUN_DIR, "restart-wait.pid")
SBC_CONF = "/usr/local/etc/sbc/sbc.conf"
KAMAILIO_CFG = "/usr/local/etc/kamailio/kamailio.cfg"
# Written by tls.py only while TLS can run (ADR-SBC-0021 D-4, D-5): it
# appears when a good certificate turns TLS on and goes when the one in use
# expires, so either change asks for a restart. A renewed certificate
# leaves it as it is and is loaded by tls.reload instead.
TLS_CFG = "/usr/local/etc/kamailio/tls/tls.cfg"
POLICY_DIR = "/usr/local/etc/kamailio/sbc-policy"
# The trunk-health list (ADR-SBC-0024): the trunks dispatcher pings.
DISPATCHER_LIST = "/usr/local/etc/kamailio/dispatcher.list"
LOCALTIME = "/etc/localtime"

# Compared by content: the files the templates write (+TARGETS), and the time
# zone, which a running Kamailio keeps from its start (RES-SBC-0008 F-9).
CONTENT_FILES = (KAMAILIO_CFG, SBC_CONF, TLS_CFG, DISPATCHER_LIST)
# Compared by size and modification time, which is cheap: the programs
# themselves, so a Kamailio or rtpproxy upgrade shows as stale too.
PROGRAMS = ("/usr/local/sbin/kamailio", "/usr/local/bin/rtpproxy")
MODULES = "/usr/local/lib/kamailio/modules/*.so"

RC_KAMAILIO = "/usr/local/etc/rc.d/kamailio"
KAMAILIO = "/usr/local/sbin/kamailio"
RESTART = ("/usr/local/sbin/configctl", "sbc", "restart")

INTERVAL = 60          # seconds between checks
SETTLE = 5             # seconds between the two idle reads
ALERT_AFTER = 24 * 3600

STATISTICS = ("stats.get_statistics", ("dialog:",))
ALLOWED = {STATISTICS}
BUSY_STATS = ("dialog:active_dialogs", "dialog:early_dialogs")


def log(line: str, priority: int) -> None:
    """One line to syslog as "os-sbc", on Kamailio's facility (local0)."""
    syslog.openlog("os-sbc", 0, syslog.LOG_LOCAL0)
    syslog.syslog(priority, line)
    syslog.closelog()


# --- What is running -------------------------------------------------------


def _policy_files(policy_dir: str) -> list[str]:
    found = []
    for top, dirs, files in os.walk(policy_dir):
        dirs.sort()
        found.extend(os.path.join(top, name) for name in sorted(files))
    return found


def fingerprint(content_files: tuple[str, ...] = CONTENT_FILES, policy_dir: str = POLICY_DIR,
                localtime: str = LOCALTIME, programs: tuple[str, ...] = PROGRAMS,
                modules: str = MODULES) -> str:
    """One SHA-256 over what Kamailio and rtpproxy load at start."""
    digest = hashlib.sha256()
    for path in (*content_files, *_policy_files(policy_dir), localtime):
        digest.update(f"file {path}\n".encode())
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            digest.update(f"{len(data)}\n".encode())
            digest.update(data)
        except OSError:
            digest.update(b"missing\n")
    for path in (*programs, *sorted(glob.glob(modules))):
        try:
            info = os.stat(path)
            digest.update(f"stat {path} {info.st_size} {info.st_mtime_ns}\n".encode())
        except OSError:
            digest.update(f"stat {path} missing\n".encode())
    return digest.hexdigest()


def record(path: str = RUNNING, value: str | None = None) -> None:
    """Write the fingerprint of what is about to start."""
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = f"{path}.new"
    with open(tmp, "w", encoding="ascii") as handle:
        handle.write((value or fingerprint()) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def recorded(path: str = RUNNING) -> str | None:
    try:
        with open(path, encoding="ascii") as handle:
            return handle.read().strip() or None
    except OSError:
        return None


def kamailio_running() -> bool:
    return subprocess.run([RC_KAMAILIO, "onestatus"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False).returncode == 0


def enabled(path: str = SBC_CONF) -> bool:
    """SBC_ENABLED from the rendered sbc.conf, as setup.sh reads it."""
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.strip() in ('SBC_ENABLED="1"', "SBC_ENABLED='1'", "SBC_ENABLED=1"):
                    return True
    except OSError:
        pass
    return False


def is_stale(running: bool, current: str, last: str | None) -> bool:
    """Stale: Kamailio runs, and what it started with is unknown or differs."""
    return running and (last is None or last != current)


# --- Calls -----------------------------------------------------------------


def calls_up(rpc=None, relay=None, fifo: str = live.RPC_FIFO) -> int | None:
    """Calls up or ringing; None when it can't be told.

    Every call has a Kamailio dialog and a relay session, so the two counts
    are compared, not added: the larger is the number of calls (#119). A
    relay session left without a dialog still counts, so the SBC is busy
    whenever either count is above 0. A value that can't be read counts as
    busy. There's one exception: a
    Kamailio with no JSON-RPC FIFO at all (built before alpha.2) leaves it to
    rtpproxy, which has a session for every call (ADR-SBC-0003).
    """
    rpc = rpc or live.rpc
    relay = relay or live.rtpproxy
    dialogs = 0
    try:
        values = live.parse_statistics(rpc(*STATISTICS, allowed=ALLOWED))
        missing = [name for name in BUSY_STATS if name not in values]
        if missing:
            return None
        dialogs = sum(max(0, values[name]) for name in BUSY_STATS)
    except live.Unavailable:
        if os.path.exists(fifo):
            return None
    try:
        reply = relay("I")
    except live.Unavailable:
        return None
    sessions = None
    for line in reply.splitlines():
        name, _, value = line.partition(":")
        if name.strip() == "active sessions":
            sessions = live.as_int(value)
    if sessions is None:
        return None
    return max(dialogs, sessions)


# --- The waiting helper ----------------------------------------------------


def helper_waiting(pid_file: str = WAIT_PID) -> tuple[bool, int]:
    """Whether `wait` runs under daemon(8), and since when.

    daemon -p keeps its pid file locked while the helper runs; the file's
    modification time is when it started.
    """
    try:
        fd = os.open(pid_file, os.O_RDONLY)
    except OSError:
        return False, 0
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                return True, int(os.fstat(fd).st_mtime)
            return False, 0
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False, 0
    finally:
        os.close(fd)


def status() -> dict:
    running = kamailio_running()
    stale = is_stale(running, fingerprint(), recorded())
    pending, since = helper_waiting()
    pending = pending and stale
    calls = calls_up() if running else 0
    return {"status": "ok", "running": running, "stale": stale, "pending": pending,
            "since": since if pending else 0, "calls": calls}


def config_ok() -> tuple[bool, str]:
    """Does Kamailio accept the configuration on disk (as sbc.sh checks)?"""
    result = subprocess.run([KAMAILIO, "-c", "-f", KAMAILIO_CFG], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, check=False)
    last = result.stdout.decode("utf-8", errors="replace").strip().splitlines()[-1:]
    return result.returncode == 0, live.clean(last[0] if last else "", 200)


class Waiter:
    """The waiting loop, with its clock and actions as attributes for tests."""

    def __init__(self, interval: float = INTERVAL, settle: float = SETTLE,
                 alert_after: float = ALERT_AFTER):
        self.interval = interval
        self.settle = settle
        self.alert_after = alert_after
        self.sleep = time.sleep
        self.clock = time.monotonic
        self.log = log
        self.enabled = enabled
        self.running = kamailio_running
        self.stale = lambda: is_stale(True, fingerprint(), recorded())
        self.calls = calls_up
        self.config_ok = config_ok
        self.restart = lambda: subprocess.run(RESTART, stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL, check=False).returncode

    def run(self) -> str:
        """Wait, then restart or give up; returns why it stopped."""
        started = self.clock()
        next_alert = started + self.alert_after
        while True:
            self.sleep(self.interval)
            if not self.enabled() or not self.running():
                return "not running"  # the next start reads the new files
            if not self.stale():
                return "up to date"  # someone pressed Apply or Restart
            if self.calls() == 0:
                self.sleep(self.settle)
                if self.calls() == 0 and self.stale():
                    return self._restart()
            now = self.clock()
            if now >= next_alert:
                hours = int((now - started) // 3600)
                self.log(f"os-sbc ALERT restart-pending: {hours} h", syslog.LOG_ALERT)
                next_alert += self.alert_after

    def _restart(self) -> str:
        ok, why = self.config_ok()
        if not ok:
            # Keep the old configuration running rather than stop the SBC;
            # the pages still show it as stale.
            self.log("os-sbc ALERT restart-pending: the upgraded configuration fails"
                     f" Kamailio's check, the SBC keeps running the old one: {why}", syslog.LOG_ALERT)
            return "check failed"
        self.log("os-sbc: restarting the SBC to load the upgraded configuration", syslog.LOG_NOTICE)
        code = self.restart()
        if code != 0:
            self.log(f"os-sbc ALERT restart-pending: configctl sbc restart failed ({code})", syslog.LOG_ALERT)
            return "restart failed"
        return "restarted"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=["record", "status", "wait"])
    # For the CI service check only; daemon(8) starts it without these.
    ap.add_argument("--interval", type=float, default=INTERVAL, help=argparse.SUPPRESS)
    ap.add_argument("--settle", type=float, default=SETTLE, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.what == "record":
        record()
    elif args.what == "status":
        print(json.dumps(status()))
    else:
        print(Waiter(interval=args.interval, settle=args.settle).run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
