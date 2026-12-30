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

"""SIP over TLS for the SBC: certificate files, checks and reload (ADR-SBC-0021).

setup   setup.sh runs it before every start. When TLS is on, it exports the
        chosen certificate, its CA chain and its key from config.xml, checks
        them, writes tls.cfg, and prints the #!define lines for
        sbc-local.cfg. A failed check prints nothing, so Kamailio starts
        without the TLS listener and plain SIP keeps working (D-4).
reload  configd's "sbc reload_tls": the ACME client's automation and the
        hourly cron job. It exports and checks again, and only when the
        files changed does it install them and run tls.reload, which keeps
        open connections and calls (D-5). It also warns once a day while the
        certificate expires within 14 days.

The only command it sends to Kamailio is tls.reload, with no parameters.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import calendar
import grp
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import syslog
import tempfile
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live  # same directory; its rpc() talks to Kamailio

CONFIG = "/conf/config.xml"
SBC_CONF = "/usr/local/etc/sbc/sbc.conf"
SBC_LOCAL = "/usr/local/etc/kamailio/sbc-local.cfg"
TLS_DIR = "/usr/local/etc/kamailio/tls"
TLS_MODULE = "/usr/local/lib/kamailio/modules/tls.so"
RUN_DIR = "/var/run/sbc"
WARNED = os.path.join(RUN_DIR, "tls-expiry-warned")
SETUP_STATE = os.path.join(RUN_DIR, "tls-setup-state")
WAIT_PID = os.path.join(RUN_DIR, "restart-wait.pid")
RESTART_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "restart.py")
# Written by OPNsense's system_trust_configure(); base FreeBSD's as a fallback.
CA_BUNDLES = ("/usr/local/etc/ssl/cert.pem", "/etc/ssl/cert.pem")

CERT_FILE = "server.pem"
KEY_FILE = "server.key"
CFG_FILE = "tls.cfg"
# The CA bundle as a hashed directory (one file per CA, named by subject
# hash), for tls.cfg's ca_path: OpenSSL then reads only the CAs a check
# needs. ca_list would load the whole bundle into every profile, about 40 MB
# of Kamailio's shared memory each (measured on 6.0.1 with 148 CAs, #105).
CA_DIR = "ca"
CA_DIGEST = "ca/.source.sha256"
DEFINE_TLS = "#!define SBC_TLS"
DEFINE_NAMECHECK = "#!define SBC_TLS_NAMECHECK"

WARN_DAYS = 14
MAX_CHAIN = 10
# Mozilla "intermediate" for TLS 1.2, ECDHE only. With TLSv1.2+, Kamailio
# gives cipher_list to TLS 1.2 alone; TLS 1.3 uses OpenSSL's own suites.
CIPHERS = (
    "ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:"
    "ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:"
    "ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305"
)

TLS_RELOAD = ("tls.reload", ())

# The same patterns the templates use: these values go into tls.cfg.
RE_IPV4 = re.compile(r"(?s)^([0-9]{1,3}[.]){3}[0-9]{1,3}(?!.)")
RE_HOST = re.compile(r"(?s)^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?!.)")
RE_UUID = re.compile(r"(?s)^[0-9a-fA-F-]{36}(?!.)")
RE_PORT = re.compile(r"(?s)^[0-9]{1,5}(?!.)")
RE_REFID = re.compile(r"(?s)^[0-9A-Za-z_-]{1,64}(?!.)")


class TlsError(Exception):
    """A certificate problem, worded for the log."""


def log(line: str, priority: int = syslog.LOG_NOTICE) -> None:
    """One line to syslog as "os-sbc", on Kamailio's facility (local0)."""
    syslog.openlog("os-sbc", 0, syslog.LOG_LOCAL0)
    syslog.syslog(priority, line)
    syslog.closelog()


# --- Settings ----------------------------------------------------------------


def sbc_conf(path: str = SBC_CONF) -> dict[str, str]:
    """KEY=value lines of sbc.conf, unquoted as sh would: the template writes
    shell quoting (bare or '...'), and a hand-written file may use "..."."""
    values: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.strip().partition("=")
                if sep and re.fullmatch(r"SBC_[A-Z_]+", key):
                    try:
                        words = shlex.split(value, comments=True)
                    except ValueError:
                        words = []
                    values[key] = words[0] if len(words) == 1 else ""
    except OSError:
        pass
    return values


def tls_wanted(conf: dict[str, str]) -> bool:
    return conf.get("SBC_ENABLED") == "1" and conf.get("SBC_TLS") == "1"


def _b64(text: str | None) -> bytes:
    try:
        return base64.b64decode((text or "").strip(), validate=False)
    except (binascii.Error, ValueError):
        return b""


def certificate(root: ET.Element, refid: str) -> tuple[str, bytes, bytes, bytes]:
    """(description, certificate, key, CA chain) for refid, from System > Trust."""
    if not RE_REFID.match(refid):
        raise TlsError("no certificate is chosen")
    for cert in root.findall("cert"):
        if cert.findtext("refid", "") != refid:
            continue
        descr = live.clean(cert.findtext("descr", "") or refid)
        crt = _b64(cert.findtext("crt"))
        prv = _b64(cert.findtext("prv"))
        if not crt:
            raise TlsError(f'certificate "{descr}" has no certificate data')
        if not prv:
            raise TlsError(f'certificate "{descr}" has no private key')
        return descr, crt, prv, chain(root, cert.findtext("caref", ""))
    raise TlsError(f"certificate {refid} is no longer in System > Trust")


def chain(root: ET.Element, caref: str) -> bytes:
    """The issuing CAs, nearest first; a missing CA ends the chain."""
    cas = {ca.findtext("refid", ""): ca for ca in root.findall("ca")}
    out = b""
    seen: set[str] = set()
    while caref and caref in cas and caref not in seen and len(seen) < MAX_CHAIN:
        seen.add(caref)
        crt = _b64(cas[caref].findtext("crt"))
        if crt:
            out += crt if crt.endswith(b"\n") else crt + b"\n"
        caref = cas[caref].findtext("caref", "") or ""
    return out


def tls_trunks(root: ET.Element) -> list[dict[str, str]]:
    """Enabled TLS trunks: uuid, address, port, verify."""
    trunks = []
    for trunk in root.findall("OPNsense/SBC/trunks/trunk"):
        if trunk.findtext("enabled", "0") != "1" or trunk.findtext("transport", "udp") != "tls":
            continue
        uuid = trunk.get("uuid", "")
        address = (trunk.findtext("address", "") or "").lower()
        port = trunk.findtext("port", "") or "5061"
        if not RE_UUID.match(uuid) or not RE_PORT.match(port):
            continue
        if not (RE_IPV4.match(address) or RE_HOST.match(address)):
            continue
        trunks.append({"uuid": uuid, "address": address, "port": port,
                       "verify": "no" if trunk.findtext("tls_verify", "1") == "0" else "yes"})
    return trunks


def name_check_supported(module: str | None = None) -> bool:
    """Does this Kamailio's tls module have verify_server_name (D-8)?"""
    module = TLS_MODULE if module is None else module
    try:
        with open(module, "rb") as handle:
            return b"verify_server_name" in handle.read()
    except OSError:
        return False


def ca_bundle(candidates: tuple[str, ...] | None = None) -> str:
    for path in CA_BUNDLES if candidates is None else candidates:
        if os.path.isfile(path):
            return path
    raise TlsError("no CA bundle to check carriers' certificates against")


# --- Checks ------------------------------------------------------------------


def _openssl(*args: str, data: bytes | None = None) -> subprocess.CompletedProcess:
    exe = shutil.which("openssl", path="/usr/local/bin:/usr/bin:/bin") or "openssl"
    return subprocess.run([exe, *args], input=data, capture_output=True, check=False)


def _date(text: str) -> int:
    """openssl's "Jan  5 12:00:00 2027 GMT" as a Unix time."""
    return calendar.timegm(time.strptime(" ".join(text.split()), "%b %d %H:%M:%S %Y %Z"))


def check(descr: str, crt: bytes, prv: bytes, now: float | None = None) -> int:
    """Check the certificate and key; return the expiry time. Raises TlsError."""
    now = time.time() if now is None else now
    dates = _openssl("x509", "-noout", "-startdate", "-enddate", data=crt)
    found = dict(line.split("=", 1) for line in dates.stdout.decode(errors="replace").splitlines()
                 if "=" in line)
    if dates.returncode != 0 or "notAfter" not in found or "notBefore" not in found:
        raise TlsError(f'certificate "{descr}" cannot be read')
    try:
        not_before, not_after = _date(found["notBefore"]), _date(found["notAfter"])
    except ValueError as exc:
        raise TlsError(f'certificate "{descr}" has unreadable dates') from exc
    if not_after <= now:
        raise TlsError(f'certificate "{descr}" expired {time.strftime("%Y-%m-%d", time.gmtime(not_after))}')
    if not_before > now:
        raise TlsError(f'certificate "{descr}" is not valid until '
                       f'{time.strftime("%Y-%m-%d", time.gmtime(not_before))}')
    cert_key = _openssl("x509", "-noout", "-pubkey", data=crt)
    key = _openssl("pkey", "-pubout", data=prv)
    if key.returncode != 0:
        raise TlsError(f'certificate "{descr}" has a private key that cannot be read')
    if cert_key.returncode != 0 or cert_key.stdout.strip() != key.stdout.strip():
        raise TlsError(f'certificate "{descr}" does not match its private key')
    return not_after


# --- Files -------------------------------------------------------------------


def tls_cfg(trunks: list[dict[str, str]], name_check: bool, tls_dir: str | None = None) -> str:
    """tls.cfg: strict default client profile, one profile per TLS trunk (D-3)."""
    tls_dir = TLS_DIR if tls_dir is None else tls_dir
    names = "verify_server_name = {}\n" if name_check else ""
    ca_path = os.path.join(tls_dir, CA_DIR)
    lines = [
        "# Generated by os-sbc tls.py from Services > SBC; do not edit.",
        "",
        "[server:default]",
        "method = TLSv1.2+",
        "verify_certificate = no",
        "require_certificate = no",
        f"certificate = {os.path.join(tls_dir, CERT_FILE)}",
        f"private_key = {os.path.join(tls_dir, KEY_FILE)}",
        f"cipher_list = {CIPHERS}",
        "",
        # A connection that matches no trunk profile fails closed.
        "[client:default]",
        "method = TLSv1.2+",
        "verify_certificate = yes",
        "require_certificate = yes",
        "verify_depth = 9",
        f"ca_path = {ca_path}",
        f"cipher_list = {CIPHERS}",
    ]
    text = "\n".join(lines) + "\n" + names.format("yes")
    for trunk in trunks:
        text += "\n".join([
            "",
            "[client:any]",
            f"server_id = {trunk['uuid']}",
            f"server_name = {trunk['address']}",
            "method = TLSv1.2+",
            f"verify_certificate = {trunk['verify']}",
            f"require_certificate = {trunk['verify']}",
            "verify_depth = 9",
            f"ca_path = {ca_path}",
            f"cipher_list = {CIPHERS}",
        ]) + "\n" + names.format(trunk["verify"])
    return text


def wanted_files(root: ET.Element, conf: dict[str, str], name_check: bool,
                 tls_dir: str | None = None) -> tuple[dict[str, bytes], int, str, bytes]:
    """The files TLS needs now, the certificate's expiry and name, and the CA bundle.

    Raises TlsError.
    """
    descr, crt, prv, ca_chain = certificate(root, conf.get("SBC_TLS_CERT", ""))
    expires = check(descr, crt, prv)
    if not crt.endswith(b"\n"):
        crt += b"\n"
    try:
        with open(ca_bundle(), "rb") as handle:
            bundle = handle.read()
    except OSError as exc:
        raise TlsError(f"the CA bundle cannot be read ({exc.strerror})") from exc
    files = {
        CERT_FILE: crt + ca_chain,
        KEY_FILE: prv,
        CA_DIGEST: hashlib.sha256(bundle).hexdigest().encode() + b"\n",
        CFG_FILE: tls_cfg(tls_trunks(root), name_check, TLS_DIR if tls_dir is None else tls_dir).encode(),
    }
    return files, expires, descr, bundle


def installed(tls_dir: str = TLS_DIR) -> dict[str, bytes]:
    found = {}
    for name in (CERT_FILE, KEY_FILE, CA_DIGEST, CFG_FILE):
        try:
            with open(os.path.join(tls_dir, name), "rb") as handle:
                found[name] = handle.read()
        except OSError:
            pass
    return found


def install(files: dict[str, bytes], tls_dir: str = TLS_DIR, group: str | None = "kamailio",
            bundle: bytes | None = None) -> None:
    """Write the files root:kamailio 0640 in a 0750 directory, each atomically.

    The CA directory is rebuilt first when the bundle changed, so tls.cfg
    never points at a missing one.
    """
    old = os.umask(0o027)
    try:
        os.makedirs(tls_dir, mode=0o750, exist_ok=True)
        gid = _gid(group)
        if gid is not None:
            os.chown(tls_dir, 0, gid)
        os.chmod(tls_dir, 0o750)
        if CA_DIGEST in files and bundle is not None and installed(tls_dir).get(CA_DIGEST) != files[CA_DIGEST]:
            build_ca_dir(tls_dir, bundle, gid)
        for name, data in files.items():
            dest = os.path.join(tls_dir, name)
            os.makedirs(os.path.dirname(dest), mode=0o750, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=f".{os.path.basename(name)}.")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                if gid is not None:
                    os.chown(tmp, 0, gid)
                os.chmod(tmp, 0o640)
                os.replace(tmp, dest)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
    finally:
        os.umask(old)


def split_pem(bundle: bytes) -> list[bytes]:
    """The certificates of a PEM bundle, one block each."""
    return [b"-----BEGIN CERTIFICATE-----" + block.split(b"-----END CERTIFICATE-----", 1)[0]
            + b"-----END CERTIFICATE-----\n"
            for block in bundle.split(b"-----BEGIN CERTIFICATE-----")[1:]
            if b"-----END CERTIFICATE-----" in block]


def build_ca_dir(tls_dir: str, bundle: bytes, gid: int | None) -> int:
    """Replace tls_dir/ca with one file per CA, named <subject hash>.<n>.

    Returns how many CAs it holds. A block openssl can't read is skipped.
    """
    target = os.path.join(tls_dir, CA_DIR)
    new, old = target + ".new", target + ".old"
    for path in (new, old):
        shutil.rmtree(path, ignore_errors=True)
    os.makedirs(new, mode=0o750)
    count: dict[str, int] = {}
    for pem in split_pem(bundle):
        result = _openssl("x509", "-noout", "-subject_hash", data=pem)
        digest = result.stdout.decode(errors="replace").strip()
        if result.returncode != 0 or not re.fullmatch(r"[0-9a-f]{8}", digest):
            continue
        n = count.get(digest, 0)
        count[digest] = n + 1
        path = os.path.join(new, f"{digest}.{n}")
        with open(path, "wb") as handle:
            handle.write(pem)
        if gid is not None:
            os.chown(path, 0, gid)
        os.chmod(path, 0o640)
    if gid is not None:
        os.chown(new, 0, gid)
    os.chmod(new, 0o750)
    if os.path.isdir(target):
        os.rename(target, old)
    os.rename(new, target)
    shutil.rmtree(old, ignore_errors=True)
    return sum(count.values())


def _gid(group: str | None) -> int | None:
    if group is None:
        return None
    try:
        return grp.getgrnam(group).gr_gid
    except KeyError:
        return None


def remove_cfg(tls_dir: str = TLS_DIR) -> None:
    """Without tls.cfg the next start leaves TLS off, and restart.py sees the change."""
    try:
        os.unlink(os.path.join(tls_dir, CFG_FILE))
    except OSError:
        pass


def warn_expiry(descr: str, expires: int, now: float | None = None, path: str | None = None) -> bool:
    """Log once a day while the certificate expires within WARN_DAYS."""
    now = time.time() if now is None else now
    path = WARNED if path is None else path
    if expires - now > WARN_DAYS * 86400:
        return False
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    try:
        with open(path, encoding="utf-8") as handle:
            if handle.read().strip() == today:
                return False
    except OSError:
        pass
    days = max(0, int((expires - now) // 86400))
    log(f'os-sbc: TLS certificate "{descr}" expires in {days} days '
        f'({time.strftime("%Y-%m-%d", time.gmtime(expires))}); renew it in System > Trust',
        syslog.LOG_WARNING)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(today + "\n")
    except OSError:
        pass
    return True


def setup_result(path: str | None = None) -> str:
    """The last recorded setup outcome; "" when none is recorded (#174)."""
    path = SETUP_STATE if path is None else path
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def record_setup_result(result: str, path: str | None = None) -> None:
    """Remember the last setup outcome so a repeated refusal logs once."""
    path = SETUP_STATE if path is None else path
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(result + "\n")
    except OSError:
        pass


def listener_on(path: str | None = None) -> bool:
    """Did the running Kamailio start with the TLS listener?"""
    path = SBC_LOCAL if path is None else path
    try:
        with open(path, encoding="utf-8") as handle:
            return DEFINE_TLS in (line.strip() for line in handle)
    except OSError:
        return False


def start_restart_wait() -> None:
    """Restart once no calls are up (ADR-SBC-0016), as after an upgrade."""
    os.makedirs(RUN_DIR, exist_ok=True)
    subprocess.run(["/usr/sbin/daemon", "-f", "-p", WAIT_PID, RESTART_HELPER, "wait"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


# --- Commands ----------------------------------------------------------------


def load_config(path: str = CONFIG) -> ET.Element | None:
    try:
        return ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None


def setup(conf: dict[str, str], root: ET.Element | None, tls_dir: str | None = None,
          module: str | None = None) -> list[str]:
    """The #!define lines for sbc-local.cfg; empty leaves TLS off."""
    tls_dir = TLS_DIR if tls_dir is None else tls_dir
    if not tls_wanted(conf):
        remove_cfg(tls_dir)
        record_setup_result("")
        return []
    name_check = name_check_supported(module)
    try:
        if root is None:
            raise TlsError("config.xml cannot be read")
        files, expires, descr, bundle = wanted_files(root, conf, name_check, tls_dir)
    except TlsError as exc:
        remove_cfg(tls_dir)
        refusal = f"os-sbc: TLS {exc}; TLS listener off, plain SIP still up"
        if setup_result() != refusal:
            log(refusal, syslog.LOG_ERR)
        record_setup_result(refusal)
        return []
    install(files, tls_dir, bundle=bundle)
    warn_expiry(descr, expires)
    if not name_check and any(t["verify"] == "yes" for t in tls_trunks(root)):
        log("os-sbc: this Kamailio cannot check carrier certificate names; TLS trunks"
            " with the certificate check on are refused until os-sbc's Kamailio is updated",
            syslog.LOG_ERR)
    record_setup_result("")
    return [DEFINE_TLS] + ([DEFINE_NAMECHECK] if name_check else [])


def reload(conf: dict[str, str], root: ET.Element | None, rpc=live.rpc, tls_dir: str | None = None,
           module: str | None = None, running: bool | None = None, on: bool | None = None,
           restart_wait=start_restart_wait) -> str:
    """Pick up a renewed certificate without dropping calls; returns what it did."""
    tls_dir = TLS_DIR if tls_dir is None else tls_dir
    if not tls_wanted(conf):
        return "tls off"
    if root is None:
        return "config unreadable"
    running = live_running() if running is None else running
    on = listener_on() if on is None else on
    try:
        files, expires, descr, bundle = wanted_files(root, conf, name_check_supported(module), tls_dir)
    except TlsError as exc:
        current = installed(tls_dir)
        still_good = False
        if CERT_FILE in current and KEY_FILE in current:
            try:
                check("installed", current[CERT_FILE], current[KEY_FILE])
                still_good = True
            except TlsError:
                pass
        if still_good:
            log(f"os-sbc: TLS {exc}; keeping the certificate in use", syslog.LOG_ERR)
            return "kept"
        # The one in use has expired too: turn TLS off at the next idle restart.
        remove_cfg(tls_dir)
        log(f"os-sbc ALERT tls-certificate: {exc}; TLS turns off at the next idle restart,"
            " plain SIP stays up", syslog.LOG_ALERT)
        if running and on:
            restart_wait()
        return "off"
    warn_expiry(descr, expires)
    if installed(tls_dir) == files:
        return "unchanged"
    install(files, tls_dir, bundle=bundle)
    if not running:
        return "installed"
    if not on:
        # TLS was off (a bad certificate); the listener needs a restart.
        log(f'os-sbc: TLS certificate "{descr}" is good again; TLS turns on at the next idle restart')
        restart_wait()
        return "restart pending"
    try:
        rpc(*TLS_RELOAD, allowed={TLS_RELOAD})
    except (live.Unavailable, ValueError) as exc:
        log(f"os-sbc ALERT tls-reload: Kamailio did not reload the TLS certificate ({exc});"
            " it keeps the previous one until a restart", syslog.LOG_ALERT)
        return "reload failed"
    log(f'os-sbc: TLS certificate "{descr}" reloaded; open connections and calls kept')
    return "reloaded"


def live_running() -> bool:
    return subprocess.run(["/usr/local/etc/rc.d/kamailio", "onestatus"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False).returncode == 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=["setup", "reload"])
    args = ap.parse_args(argv)
    conf = sbc_conf()
    root = load_config()
    if args.what == "setup":
        for line in setup(conf, root):
            print(line)
    else:
        print(reload(conf, root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
