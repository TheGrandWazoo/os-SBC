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

"""Live view of the SBC for configd: calls, stats, bans, trunks or sources, as JSON.

DES-SBC-0003. Asks Kamailio over JSON-RPC on its FIFO and rtpproxy over its control socket, using only the read-only commands in
ALLOWED. Nothing is stored. Everything a caller can write in a SIP header is
trimmed to printable ASCII before it leaves (THR-SBC-0027).
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import pwd
import secrets
import select
import socket
import sys
import time
import xml.etree.ElementTree as ET

RPC_FIFO = "/var/run/kamailio/kamailio_rpc.fifo"
RPC_REPLY_DIR = "/var/run/kamailio"
RPC_REPLY_MAX = 8 * 1024 * 1024
RPC_USER = "kamailio"
RTPPROXY = ("127.0.0.1", 7722)
# The carrier media relay (ADR-SBC-0020), only when a trunk lists media
# networks; setup.sh then enables it in this file.
RTPPROXY_CARRIER = ("127.0.0.1", 7723)
CARRIER_RC = "/etc/rc.conf.d/rtpproxy_carrier"
CONFIG = "/conf/config.xml"
TIMEOUT = 2.0

MAX_CALLS = 500
MAX_BANS = 500
MAX_TRUNKS = 100
MAX_SOURCES = 10  # the busiest remote-phone sources shown (DES-SBC-0004 11)
BUCKET = 300  # the fraud table's 5-minute buckets; 12 make an hour (DES-SBC-0004 4)
LIVE_STATES = {1, 2, 3, 4}
FIELD_MAX = 64

# The only commands this helper ever sends (THR-SBC-0018). Parameters are
# fixed here too: nothing from the caller reaches Kamailio or rtpproxy.
ALLOWED = {
    ("dlg.list", ()),
    ("stats.get_statistics", ("core:", "dialog:", "shmem:", "sl:", "script:")),
    ("htable.stats", ()),
    ("htable.dump", ("ipban",)),
    ("htable.dump", ("fraud",)),
    ("htable.get", ("sbcctl", "outbound_block")),
    # Trunk health (ADR-SBC-0024 point 10): each probed trunk's state.
    ("dispatcher.list", ()),
}
RTPPROXY_ALLOWED = {"I"}

# dlg.list states (Kamailio dialog module; RES-SBC-0006 F-3, F-4).
STATES = {1: "ringing", 2: "ringing", 3: "answered", 4: "answered", 5: "ending"}
DIRECTIONS = {"trunk-in", "trunk-out", "phone-in", "phone-out"}

# Load figures: name in the output -> Kamailio statistic (DES-SBC-0003 4).
STATS = {
    "active_calls": "dialog:active_dialogs",
    "ringing_calls": "dialog:early_dialogs",
    "sip_requests": "core:rcv_requests",
    "error_replies": "sl:sent_err_replies",
    "shm_used": "shmem:real_used_size",
    "shm_total": "shmem:total_size",
}


class Unavailable(Exception):
    """A daemon did not answer."""


def clean(value: object, limit: int = FIELD_MAX) -> str:
    """Printable ASCII only, at most `limit` characters (THR-SBC-0027)."""
    text = value if isinstance(value, str) else ""
    return "".join(c if " " <= c <= "~" else "?" for c in text[:limit])


def uri_user(uri: object) -> str:
    """The user part of a sip: or sips: URI, or "" when it has none."""
    if not isinstance(uri, str):
        return ""
    rest = uri.split(":", 1)[1] if ":" in uri else uri
    rest = rest.split(";", 1)[0].split("?", 1)[0]
    return clean(rest.rsplit("@", 1)[0]) if "@" in rest else ""


def address(value: object) -> str:
    """An IP address as text, or "" for anything else."""
    try:
        return str(ipaddress.ip_address(value)) if isinstance(value, str) else ""
    except ValueError:
        return ""


def as_int(value: object) -> int:
    """Kamailio's numbers, which may come as int or text; 0 when neither."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return 0


# --- Kamailio and rtpproxy -------------------------------------------------


def rpc(method: str, params: tuple[str | int, ...] = (), timeout: float = TIMEOUT,
        allowed: set[tuple[str, tuple[str | int, ...]]] = ALLOWED):
    """One JSON-RPC call to Kamailio over its FIFO; returns its result.

    Kamailio writes the reply to a FIFO this helper creates in
    /var/run/kamailio, which only kamailio and root can enter. The datagram
    transport is not used: FreeBSD caps a Unix datagram at 8 KB, about 11
    calls of dlg.list (RES-SBC-0006, update of 2026-12-22).
    """
    if (method, tuple(params)) not in allowed:
        raise ValueError(f"RPC not allowed: {method}")
    # jsonrpcs takes only letters, digits and "_" in a reply name, and opens
    # it in its reply directory.
    name = f"sbc_live_{secrets.token_hex(8)}"
    path = os.path.join(RPC_REPLY_DIR, name)
    try:
        os.mkfifo(path, 0o600)
    except OSError as exc:
        raise Unavailable(str(exc)) from exc
    reader = -1
    try:
        try:
            # Kamailio's workers run as kamailio (RES-SBC-0006 F-2).
            owner = pwd.getpwnam(RPC_USER)
            os.chown(path, owner.pw_uid, owner.pw_gid)
            # Open the reply end first: Kamailio opens it without blocking.
            reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            request = {"jsonrpc": "2.0", "method": method, "reply_name": name, "id": 1}
            if params:
                request["params"] = list(params)
            writer = os.open(RPC_FIFO, os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(writer, (json.dumps(request) + "\n").encode())
            finally:
                os.close(writer)
        except (OSError, KeyError) as exc:
            # ENXIO or ENOENT: Kamailio is not running or has no FIFO.
            raise Unavailable(str(exc)) from exc
        data = b""
        started = False
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise Unavailable("no reply")
            ready, _, _ = select.select([reader], [], [], min(left, 0.2))
            if not ready:
                continue
            chunk = os.read(reader, 65536)
            if chunk:
                data += chunk
                started = True
                if len(data) > RPC_REPLY_MAX:
                    raise Unavailable("reply too large")
            elif started:
                break  # Kamailio closed its end: the reply is complete.
            else:
                time.sleep(0.02)  # no writer yet
        try:
            reply = json.loads(data)
        except ValueError as exc:
            raise Unavailable("unreadable reply") from exc
        if not isinstance(reply, dict) or "result" not in reply:
            raise Unavailable("error reply")
        return reply["result"]
    finally:
        if reader >= 0:
            os.close(reader)
        try:
            os.unlink(path)
        except OSError:
            pass


def rtpproxy(command: str, timeout: float = TIMEOUT,
             address: tuple[str, int] | None = None) -> str:
    """One command to an rtpproxy control socket, the main relay unless the
    carrier media relay is named; returns the reply text."""
    if command not in RTPPROXY_ALLOWED:
        raise ValueError(f"rtpproxy command not allowed: {command}")
    address = address or RTPPROXY
    if address not in (RTPPROXY, RTPPROXY_CARRIER):
        raise ValueError(f"not an SBC relay: {address}")
    # rtpproxy answers a cookie it saw in the last 35 seconds from its reply
    # cache (rtpp_command_async.c), so every query needs its own: with the
    # pid alone, restart.py's second idle check got the first one's reply.
    cookie = f"sbc{os.getpid()}-{secrets.token_hex(4)}"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendto(f"{cookie} {command}".encode(), address)
            data = sock.recv(65535).decode("ascii", errors="replace")
        except (TimeoutError, OSError) as exc:
            raise Unavailable("no reply") from exc
    if not data.startswith(cookie + " "):
        raise Unavailable("wrong cookie")
    return data[len(cookie) + 1:]


# --- Settings --------------------------------------------------------------


def settings(path: str) -> tuple[dict[str, str], int]:
    """Trunk names by UUID, and the ban time in minutes, from config.xml."""
    names: dict[str, str] = {}
    ban_minutes = 60
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return names, ban_minutes
    sbc = root.find("OPNsense/SBC")
    if sbc is None:
        return names, ban_minutes
    for trunk in sbc.findall("trunks/trunk"):
        uuid = trunk.get("uuid", "")
        if uuid:
            names[uuid] = clean(trunk.findtext("description", ""))
    minutes = as_int(sbc.findtext("security/ban_time", "60"))
    if 1 <= minutes <= 10080:
        ban_minutes = minutes
    return names, ban_minutes


def source_limit(path: str) -> int:
    """Calls at once from one WAN source that is not a trunk (#106)."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return 10
    limit = as_int(root.findtext("OPNsense/SBC/security/source_concurrent", "10"))
    return limit if 1 <= limit <= 1000 else 10


def trunk_settings(path: str) -> list[dict]:
    """Enabled trunks with their outbound limits, in config order."""
    trunks: list[dict] = []
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return trunks
    for trunk in root.findall("OPNsense/SBC/trunks/trunk"):
        if trunk.findtext("enabled", "0") != "1":
            continue
        concurrent = as_int(trunk.findtext("limit_concurrent", "10"))
        hourly = as_int(trunk.findtext("limit_hourly", "60"))
        trunks.append({
            "uuid": trunk.get("uuid", ""),
            "name": clean(trunk.findtext("description", "")),
            "concurrent_limit": concurrent if 1 <= concurrent <= 1000 else 10,
            "hourly_limit": hourly if 1 <= hourly <= 10000 else 60,
        })
    return trunks[:MAX_TRUNKS]


# --- Parsing (T-MON-1, T-MON-2) --------------------------------------------


def parse_calls(result: object, names: dict[str, str], now: int) -> dict:
    """dlg.list -> the calls the live page shows."""
    entries = [e for e in result if isinstance(e, dict)] if isinstance(result, list) else []
    # A dialog that ended without being answered is a call setup that failed
    # or was challenged for a password, not a call ending: Kamailio lists it
    # for a few seconds, with no labels (RES-SBC-0006, update).
    entries = [e for e in entries if not (as_int(e.get("state")) == 5 and not as_int(e.get("start_ts")))]
    entries.sort(key=lambda e: as_int(e.get("init_ts")))
    calls = []
    for entry in entries[:MAX_CALLS]:
        variables: dict[str, object] = {}
        for item in entry.get("variables") or []:
            if isinstance(item, dict):
                variables.update(item)
        direction = variables.get("sbc_dir")
        direction = direction if direction in DIRECTIONS else ""
        uuid = variables.get("sbc_trunk")
        state = STATES.get(as_int(entry.get("state")), "unknown")
        start = as_int(entry.get("start_ts"))
        init = as_int(entry.get("init_ts"))
        calls.append({
            "direction": direction,
            "trunk": names.get(uuid, "") if isinstance(uuid, str) else "",
            "phone": address(variables.get("sbc_peer")),
            "caller": uri_user(entry.get("from_uri")),
            "callee": uri_user(entry.get("to_uri")),
            "state": state,
            "duration": max(0, as_int(entry.get("duration"))) if start else 0,
            "ringing_for": max(0, now - init) if not start and init else 0,
        })
    return {"status": "ok", "total": len(entries), "calls": calls}


def parse_statistics(result: object) -> dict[str, int]:
    """'group:name = value' strings -> {name: int}."""
    values: dict[str, int] = {}
    for line in result if isinstance(result, list) else []:
        if isinstance(line, str) and " = " in line:
            name, value = line.split(" = ", 1)
            values[name.strip()] = as_int(value)
    return values


def parse_rtpproxy(reply: str) -> dict[str, int]:
    """rtpproxy 'I' reply -> active sessions and streams (RES-SBC-0006 F-9)."""
    values = {}
    for line in reply.splitlines():
        name, _, value = line.partition(":")
        values[name.strip()] = as_int(value)
    return {"relay_sessions": values.get("active sessions", 0),
            "relay_streams": values.get("active streams", 0)}


def bans_count(result: object) -> int:
    for table in result if isinstance(result, list) else []:
        if isinstance(table, dict) and table.get("name") == "ipban":
            return as_int(table.get("all"))
    return 0


def carrier_relay_enabled(path: str = CARRIER_RC) -> bool:
    """Whether setup.sh set up the carrier media relay (ADR-SBC-0020).

    setup.sh marks it with rtpproxy_carrier_sbc="YES"; on an HA pair the
    enable line stays NO (ADR-SBC-0023). A file from before #108 has only
    the enable line, until the next start rewrites it.
    """
    try:
        with open(path, encoding="ascii", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return False
    return 'rtpproxy_carrier_sbc="YES"' in lines or 'rtpproxy_carrier_enable="YES"' in lines


def build_stats(statistics: object | None, tables: object | None, relay: str | None,
                carrier: str | None = None, carrier_enabled: bool = False) -> dict:
    """The load figures; a daemon that did not answer is reported as such.

    With the carrier media relay enabled, its sessions and streams are
    added to the relay figures, and its own state is reported."""
    out: dict = {"status": "ok",
                 "kamailio": "running" if statistics is not None else "not responding",
                 "rtpproxy": "running" if relay is not None else "not responding",
                 "stats": {}}
    if statistics is not None:
        values = parse_statistics(statistics)
        for name, key in STATS.items():
            out["stats"][name] = values.get(key, 0)
        # Every INVITE the PBX challenges ends a dialog as failed, even when
        # the call then succeeds (RES-SBC-0006 F-6).
        failed = values.get("dialog:failed_dialogs", 0)
        challenged = values.get("script:sbc:challenged_invites", 0)
        out["stats"]["failed_calls"] = max(0, failed - challenged)
        out["stats"]["banned_sources"] = bans_count(tables)
    if relay is not None:
        out["stats"].update(parse_rtpproxy(relay))
    if carrier_enabled:
        out["carrier_relay"] = "running" if carrier is not None else "not responding"
        if carrier is not None:
            for name, value in parse_rtpproxy(carrier).items():
                out["stats"][name] = out["stats"].get(name, 0) + value
    return out


def parse_bans(result: object, ban_minutes: int) -> dict:
    """htable.dump ipban -> addresses and when each ban ends (F-7)."""
    bans = []
    for entry in result if isinstance(result, list) else []:
        for slot in entry.get("slot", []) if isinstance(entry, dict) else []:
            if not isinstance(slot, dict):
                continue
            ip = address(slot.get("name"))
            if not ip:
                continue
            since = as_int(slot.get("value"))
            # Bans set before alpha.2 hold 1, not their start time.
            since = since if since > 1_000_000_000 else 0
            bans.append({"address": ip, "since": since,
                         "until": since + ban_minutes * 60 if since else 0})
    bans.sort(key=lambda b: (-b["since"], b["address"]))
    return {"status": "ok", "ban_minutes": ban_minutes, "total": len(bans),
            "bans": bans[:MAX_BANS]}


def outbound_now(result: object) -> dict[str, int]:
    """dlg.list -> outbound calls up or ringing, by trunk UUID."""
    counts: dict[str, int] = {}
    for entry in result if isinstance(result, list) else []:
        if not isinstance(entry, dict) or as_int(entry.get("state")) not in LIVE_STATES:
            continue
        variables: dict[str, object] = {}
        for item in entry.get("variables") or []:
            if isinstance(item, dict):
                variables.update(item)
        uuid = variables.get("sbc_trunk")
        if variables.get("sbc_dir") == "trunk-out" and isinstance(uuid, str):
            counts[uuid] = counts.get(uuid, 0) + 1
    return counts


def last_hour(result: object, now: int) -> dict[tuple[str, str], int]:
    """htable.dump fraud -> {(kind, uuid): count} over the last 12 buckets.

    Keys are "out:<uuid>:<bucket>" (calls let through) and
    "ref:<uuid>:<bucket>" (calls refused), bucket = time / 300. Refusals by
    the per-source limit are "ref:sources:<bucket>" (#106).
    """
    first = now // BUCKET - 11
    totals: dict[tuple[str, str], int] = {}
    for entry in result if isinstance(result, list) else []:
        for slot in entry.get("slot", []) if isinstance(entry, dict) else []:
            if not isinstance(slot, dict) or not isinstance(slot.get("name"), str):
                continue
            parts = slot["name"].split(":")
            if len(parts) != 3 or parts[0] not in ("out", "ref") or not parts[2].isdigit():
                continue
            if int(parts[2]) < first:
                continue
            key = (parts[0], parts[1])
            totals[key] = totals.get(key, 0) + max(0, as_int(slot.get("value")))
    return totals


def phone_sources(result: object) -> dict[str, int]:
    """dlg.list -> calls up or ringing from remote phones, by source address."""
    counts: dict[str, int] = {}
    for entry in result if isinstance(result, list) else []:
        if not isinstance(entry, dict) or as_int(entry.get("state")) not in LIVE_STATES:
            continue
        variables: dict[str, object] = {}
        for item in entry.get("variables") or []:
            if isinstance(item, dict):
                variables.update(item)
        peer = address(variables.get("sbc_peer"))
        if variables.get("sbc_dir") == "phone-in" and peer:
            counts[peer] = counts.get(peer, 0) + 1
    return counts


def build_sources(limit: int, dialogs: object, fraud: object, now: int) -> dict:
    """The per-source call limit and the busiest sources (DES-SBC-0004 section 11)."""
    counts = phone_sources(dialogs)
    # IPv4 before IPv6: the two can't be compared with each other.
    ips = {a: ipaddress.ip_address(a) for a in counts}
    busiest = sorted(counts.items(), key=lambda item: (-item[1], ips[item[0]].version, ips[item[0]]))
    return {"status": "ok", "limit": limit,
            "refused_last_hour": last_hour(fraud, now).get(("ref", "sources"), 0),
            "total": len(counts),
            "sources": [{"address": a, "calls": n} for a, n in busiest[:MAX_SOURCES]]}


def parse_block(result: object) -> bool | None:
    """htable.get sbcctl outbound_block -> True, False, or None if unknown."""
    item = result.get("item") if isinstance(result, dict) else None
    value = item.get("value") if isinstance(item, dict) else None
    if isinstance(value, bool) or value not in (0, 1, "0", "1"):
        return None
    return int(value) == 1


# dispatcher.list FLAGS, first letter (Kamailio dispatcher): Active and
# Trying (it missed a ping, not yet enough to be down) are up; Inactive and
# Disabled are down.
HEALTH_STATES = {"A": "up", "T": "up", "I": "down", "D": "down"}


def parse_health(result: object) -> dict[str, str]:
    """dispatcher.list -> "up" or "down" by trunk UUID (the list's duid).

    Walks the reply for destinations rather than trusting its exact shape,
    a few levels deep only. A trunk that isn't in the list isn't probed.
    """
    health: dict[str, str] = {}

    def walk(node: object, depth: int) -> None:
        if depth > 8 or len(health) >= MAX_TRUNKS:
            return
        if isinstance(node, dict):
            attrs = node.get("ATTRS")
            flags = node.get("FLAGS")
            if isinstance(attrs, dict) and isinstance(flags, str) and flags[:1] in HEALTH_STATES:
                uuid = clean(attrs.get("DUID"))
                if uuid:
                    health[uuid] = HEALTH_STATES[flags[:1]]
                return
            for value in node.values():
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)

    walk(result, 0)
    return health


def build_trunks(trunks: list[dict], dialogs: object, fraud: object, now: int,
                 block: object = None, health: dict[str, str] | None = None) -> dict:
    """The live page's Trunks table (DES-SBC-0004 section 8), with each
    trunk's health: up, down, or not probed (ADR-SBC-0024 point 10)."""
    health = health or {}
    up = outbound_now(dialogs)
    hour = last_hour(fraud, now)
    rows = []
    for trunk in trunks:
        uuid = trunk["uuid"]
        rows.append({
            "name": trunk["name"],
            "outbound_now": up.get(uuid, 0),
            "concurrent_limit": trunk["concurrent_limit"],
            "last_hour": hour.get(("out", uuid), 0),
            "hourly_limit": trunk["hourly_limit"],
            "refused_last_hour": hour.get(("ref", uuid), 0),
            "health": health.get(uuid, "not probed"),
        })
    # The kill switch as Kamailio holds it, for the page's banner (section 6).
    return {"status": "ok", "outbound_block": parse_block(block), "trunks": rows}


# --- Commands --------------------------------------------------------------


def calls(config: str) -> dict:
    names, _ = settings(config)
    try:
        result = rpc("dlg.list")
    except Unavailable:
        return {"status": "kamailio not responding", "total": 0, "calls": []}
    return parse_calls(result, names, int(time.time()))


def stats(_config: str) -> dict:
    try:
        statistics = rpc("stats.get_statistics", ("core:", "dialog:", "shmem:", "sl:", "script:"))
        tables = rpc("htable.stats")
    except Unavailable:
        statistics = tables = None
    try:
        relay = rtpproxy("I")
    except Unavailable:
        relay = None
    enabled = carrier_relay_enabled()
    carrier = None
    if enabled:
        try:
            carrier = rtpproxy("I", address=RTPPROXY_CARRIER)
        except Unavailable:
            carrier = None
    return build_stats(statistics, tables, relay, carrier, enabled)


def bans(config: str) -> dict:
    _, ban_minutes = settings(config)
    try:
        result = rpc("htable.dump", ("ipban",))
    except Unavailable:
        return {"status": "kamailio not responding", "ban_minutes": ban_minutes, "total": 0, "bans": []}
    return parse_bans(result, ban_minutes)


def trunks(config: str) -> dict:
    settings_ = trunk_settings(config)
    try:
        dialogs = rpc("dlg.list")
        fraud = rpc("htable.dump", ("fraud",))
    except Unavailable:
        return {"status": "kamailio not responding", "outbound_block": None, "trunks": []}
    try:
        block = rpc("htable.get", ("sbcctl", "outbound_block"))
    except Unavailable:
        block = None  # a Kamailio from before the kill switch
    try:
        health = parse_health(rpc("dispatcher.list"))
    except Unavailable:
        health = {}  # dispatcher isn't loaded: no trunk is probed
    return build_trunks(settings_, dialogs, fraud, int(time.time()), block, health)


def sources(config: str) -> dict:
    limit = source_limit(config)
    try:
        dialogs = rpc("dlg.list")
        fraud = rpc("htable.dump", ("fraud",))
    except Unavailable:
        return {"status": "kamailio not responding", "limit": limit, "refused_last_hour": 0,
                "total": 0, "sources": []}
    return build_sources(limit, dialogs, fraud, int(time.time()))


COMMANDS = {"calls": calls, "stats": stats, "bans": bans, "trunks": trunks, "sources": sources}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=sorted(COMMANDS))
    ap.add_argument("--config", default=CONFIG, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    print(json.dumps(COMMANDS[args.what](args.config)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
