"""HA: the SBC runs on the CARP master only (#108, ADR-SBC-0023).

carp.sh reads the CARP state of the SBC's VIPs from ifconfig. setup.sh
refuses to set up on a backup, uses the chosen external and LAN addresses,
and leaves the services off at boot on a pair. sbc.sh's carp action starts
or stops the SBC to match the state of all its VIPs. These run the scripts
in a sandbox: their absolute paths point into tmp_path, and ifconfig, the
rc scripts, configctl, lockf and the root-only tools are stand-ins. The
failover itself is a lab check (DES-SBC-0005 section 7).
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "src/opnsense/scripts/OPNsense/SBC"
SRC = ROOT / "src"
MODEL = SRC / "opnsense/mvc/app/models/OPNsense/SBC"

# One WAN and one LAN device, as `ifconfig <dev>` prints them on FreeBSD.
IFCONFIG = {
    "vtnet0": ["inet 198.51.100.2 netmask 0xffffff00 broadcast 198.51.100.255",
               "inet 198.51.100.1 netmask 0xffffff00 broadcast 198.51.100.255 vhid 1",
               "carp: {s1} vhid 1 advbase 1 advskew 0"],
    "vtnet1": ["inet 192.168.202.3 netmask 0xffffff00 broadcast 192.168.202.255",
               "inet 192.168.202.1 netmask 0xffffff00 broadcast 192.168.202.255 vhid 2",
               "inet 192.168.202.2 netmask 0xffffff00 broadcast 192.168.202.255 vhid 3",
               "carp: {s2} vhid 2 advbase 1 advskew 0",
               "carp: {s3} vhid 3 advbase 1 advskew 0"],
}


def stand_in(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def fake_ifconfig(bin_dir: Path, states: tuple[str, str, str]) -> None:
    s1, s2, s3 = states
    cases = ""
    for dev, lines in IFCONFIG.items():
        text = "\\n".join(f"\\t{line}" for line in lines).format(s1=s1, s2=s2, s3=s3)
        cases += f'    {dev}) printf "{dev}: flags=8843<UP>\\n{text}\\n" ;;\n'
    stand_in(bin_dir, "ifconfig", f'case "$1" in\n{cases}    *) exit 1 ;;\nesac\n')


@pytest.fixture
def sandbox(tmp_path: Path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    # Root-only or FreeBSD-only tools record their call and succeed.
    for name in ("install", "chown", "chmod", "logger"):
        stand_in(bin_dir, name, f'echo "{name} $*" >> "{log}"\n')
    # lockf -k -t N FILE CMD...: run the command.
    stand_in(bin_dir, "lockf", 'shift 4\nexec "$@"\n')
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for helper in ("tls.py", "restart.py", "hangup.py"):
        stand_in(scripts, helper, f'echo "{helper} $*" >> "{log}"\n')
    (scripts / "carp.sh").write_text((SCRIPTS / "carp.sh").read_text())
    (tmp_path / "rc.conf.d").mkdir()
    (tmp_path / "etc").mkdir()
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    env.pop("SBC_SETUP_DONE", None)
    env.pop("SBC_CARP_LOCKED", None)
    return tmp_path, bin_dir, scripts, log, env


def sbc_conf(tmp: Path, carp: str, ext_vip: str = "198.51.100.1", int_vip: str = "192.168.202.1") -> None:
    (tmp / "etc/sbc.conf").write_text(
        "SBC_ENABLED=1\nSBC_EXT_IF=vtnet0\nSBC_INT_IF=vtnet1\nSBC_EXT_ADV=''\n"
        "SBC_SIP_PORT=5060\nSBC_RTP_MIN=10000\nSBC_RTP_MAX=20000\n"
        "SBC_CARRIER_IP=192.168.202.2\nSBC_TRUNKS=1\nSBC_CARRIER_RELAY=0\n"
        f"SBC_EXT_VIP='{ext_vip}'\nSBC_INT_VIP='{int_vip}'\nSBC_CARP='{carp}'\n"
        "SBC_TLS=0\n"
    )


def run_setup(sandbox) -> subprocess.CompletedProcess:
    tmp, _bin, scripts, _log, env = sandbox
    text = (SCRIPTS / "setup.sh").read_text()
    for old, new in (
        ("SELF=/usr/local/opnsense/scripts/OPNsense/SBC/setup.sh", f"SELF={scripts}/setup.sh"),
        ("CONF=/usr/local/etc/sbc/sbc.conf", f"CONF={tmp}/etc/sbc.conf"),
        ("LOCAL=/usr/local/etc/kamailio/sbc-local.cfg", f"LOCAL={tmp}/etc/sbc-local.cfg"),
        ("RCCONF=/etc/rc.conf.d", f"RCCONF={tmp}/rc.conf.d"),
        ("POLICY=/usr/local/etc/kamailio/sbc-policy", f"POLICY={tmp}/none"),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    script = scripts / "setup.sh"
    script.write_text(text)
    return subprocess.run(["sh", str(script)], capture_output=True, text=True, env=env, check=False)


def rc(tmp: Path, name: str) -> str:
    return (tmp / "rc.conf.d" / name).read_text()


CARP = "1@vtnet0 2@vtnet1 3@vtnet1"


# carp.sh

def carp_call(sandbox, carp: str, call: str) -> subprocess.CompletedProcess:
    _tmp, _bin, scripts, _log, env = sandbox
    body = f'SBC_CARP="{carp}"\n. {scripts}/carp.sh\n{call}\n'
    return subprocess.run(["sh", "-c", body], capture_output=True, text=True, env=env, check=False)


def test_master_only_when_every_vip_is_master(sandbox):
    fake_ifconfig(sandbox[1], ("MASTER", "MASTER", "MASTER"))
    assert carp_call(sandbox, CARP, "carp_master").returncode == 0
    fake_ifconfig(sandbox[1], ("MASTER", "MASTER", "BACKUP"))
    out = carp_call(sandbox, CARP, 'carp_master || echo "$CARP_NOT_MASTER"')
    assert out.stdout == "3@vtnet1 BACKUP\n"


def test_a_missing_vhid_is_not_master(sandbox):
    fake_ifconfig(sandbox[1], ("MASTER", "MASTER", "MASTER"))
    out = carp_call(sandbox, "7@vtnet0", 'carp_master || echo "$CARP_NOT_MASTER"')
    assert out.stdout == "7@vtnet0 missing\n"


def test_a_single_firewall_is_always_master(sandbox):
    fake_ifconfig(sandbox[1], ("BACKUP", "BACKUP", "BACKUP"))
    assert carp_call(sandbox, "", "carp_master").returncode == 0


def test_only_the_sbcs_vips_are_ours(sandbox):
    assert carp_call(sandbox, CARP, "carp_ours 2@vtnet1").returncode == 0
    assert carp_call(sandbox, CARP, "carp_ours 9@vtnet0").returncode == 1
    assert carp_call(sandbox, CARP, "carp_ours 1@vtnet").returncode == 1


# setup.sh

def test_setup_refuses_on_a_backup_without_an_error(sandbox):
    tmp, bin_dir, _scripts, log, _env = sandbox
    fake_ifconfig(bin_dir, ("MASTER", "BACKUP", "MASTER"))
    sbc_conf(tmp, CARP)
    out = run_setup(sandbox)
    assert out.returncode == 0, out.stderr
    assert "CARP backup here (2@vtnet1 BACKUP)" in out.stderr
    assert "logger -t os-sbc -p local0.warning" in log.read_text()
    assert rc(tmp, "kamailio") == 'kamailio_enable="NO"\n'
    assert not (tmp / "etc/sbc-local.cfg").exists()


def test_setup_on_the_master_uses_the_vips_and_leaves_boot_to_the_hooks(sandbox):
    tmp, bin_dir, _scripts, _log, _env = sandbox
    fake_ifconfig(bin_dir, ("MASTER", "MASTER", "MASTER"))
    sbc_conf(tmp, CARP)
    out = run_setup(sandbox)
    assert out.returncode == 0, out.stderr
    local = (tmp / "etc/sbc-local.cfg").read_text()
    assert '#!substdef "!SBC_EXT_IP!198.51.100.1!g"' in local
    assert '#!substdef "!SBC_INT_IP!192.168.202.1!g"' in local
    kamailio = rc(tmp, "kamailio")
    assert 'kamailio_enable="NO"' in kamailio and 'kamailio_sbc="YES"' in kamailio
    rtpproxy = rc(tmp, "rtpproxy")
    assert 'rtpproxy_enable="NO"' in rtpproxy and 'rtpproxy_sbc="YES"' in rtpproxy
    assert 'rtpproxy_laddr="192.168.202.1/198.51.100.1"' in rtpproxy
    assert f"CARP master for {CARP}" in out.stdout


def test_setup_on_a_single_firewall_is_unchanged(sandbox):
    tmp, bin_dir, _scripts, _log, _env = sandbox
    fake_ifconfig(bin_dir, ("BACKUP", "BACKUP", "BACKUP"))
    sbc_conf(tmp, "", ext_vip="", int_vip="")
    out = run_setup(sandbox)
    assert out.returncode == 0, out.stderr
    local = (tmp / "etc/sbc-local.cfg").read_text()
    assert '#!substdef "!SBC_EXT_IP!198.51.100.2!g"' in local
    assert '#!substdef "!SBC_INT_IP!192.168.202.3!g"' in local
    assert 'kamailio_enable="YES"' in rc(tmp, "kamailio")
    assert "CARP" not in out.stdout


def test_setup_refuses_a_chosen_address_that_is_not_on_its_interface(sandbox):
    tmp, bin_dir, _scripts, _log, _env = sandbox
    fake_ifconfig(bin_dir, ("MASTER", "MASTER", "MASTER"))
    sbc_conf(tmp, "", ext_vip="198.51.100.9")
    out = run_setup(sandbox)
    assert out.returncode == 1
    assert "external address 198.51.100.9 is not on vtnet0" in out.stderr


@pytest.mark.parametrize("carp", ["1@vtnet0;reboot", "x@vtnet0", "1@", "@vtnet0", "1@vt net0"])
def test_setup_refuses_a_bad_carp_list(sandbox, carp):
    tmp, bin_dir, _scripts, _log, _env = sandbox
    fake_ifconfig(bin_dir, ("MASTER", "MASTER", "MASTER"))
    sbc_conf(tmp, carp)
    out = run_setup(sandbox)
    assert out.returncode == 1
    assert "invalid CARP VIP list" in out.stderr


# sbc.sh carp

def run_carp(sandbox, running: bool, *args: str) -> list[str]:
    tmp, bin_dir, scripts, log, env = sandbox
    rcd = tmp / "rc.d"
    rcd.mkdir(exist_ok=True)
    for svc in ("kamailio", "rtpproxy", "rtpproxy_carrier"):
        stand_in(rcd, svc, f'echo "rc {svc} $1" >> "{log}"\n'
                           f'[ "$1" = onestatus ] && exit {0 if running else 1}\nexit 0\n')
    stand_in(bin_dir, "configctl", f'echo "configctl $*" >> "{log}"\n')
    stand_in(scripts, "setup.sh", f'echo "setup" >> "{log}"\n')
    (tmp / "rc.conf.d/kamailio").write_text('kamailio_enable="NO"\nkamailio_sbc="YES"\n')
    text = (SCRIPTS / "sbc.sh").read_text()
    for old, new in (
        ("SETUP=/usr/local/opnsense/scripts/OPNsense/SBC/setup.sh", f"SETUP={scripts}/setup.sh"),
        ("HANGUP=/usr/local/opnsense/scripts/OPNsense/SBC/hangup.py", f"HANGUP={scripts}/hangup.py"),
        ("CARP_SH=/usr/local/opnsense/scripts/OPNsense/SBC/carp.sh", f"CARP_SH={scripts}/carp.sh"),
        ("CONF=/usr/local/etc/sbc/sbc.conf", f"CONF={tmp}/etc/sbc.conf"),
        ("RCD=/usr/local/etc/rc.d", f"RCD={rcd}"),
        ("/usr/local/sbin/configctl", "configctl"),
        ("/usr/local/sbin/kamailio -c", "true"),
        ("/etc/rc.conf.d/", f"{tmp}/rc.conf.d/"),
        ("/var/run/sbc/running.sha256", f"{tmp}/running.sha256"),
    ):
        assert old in text, old
        text = text.replace(old, new)
    script = scripts / "sbc.sh"
    script.write_text(text)
    script.chmod(0o755)
    log.write_text("")
    out = subprocess.run([str(script), "carp", *args], capture_output=True, text=True, env=env, check=False)
    assert out.returncode == 0, out.stderr
    return [line for line in log.read_text().splitlines() if not line.startswith("logger")]


def test_carp_starts_on_the_new_master_after_rendering(sandbox):
    tmp, bin_dir = sandbox[0], sandbox[1]
    fake_ifconfig(bin_dir, ("MASTER", "MASTER", "MASTER"))
    sbc_conf(tmp, CARP)
    calls = run_carp(sandbox, False, "2@vtnet1")
    assert calls[:2] == ["rc kamailio onestatus", "configctl template reload OPNsense/SBC"]
    assert "setup" in calls
    assert calls[-2:] == ["rc rtpproxy onestart", "rc kamailio onestart"]


def test_carp_leaves_a_running_master_alone(sandbox):
    tmp, bin_dir = sandbox[0], sandbox[1]
    fake_ifconfig(bin_dir, ("MASTER", "MASTER", "MASTER"))
    sbc_conf(tmp, CARP)
    assert run_carp(sandbox, True, "1@vtnet0") == ["rc kamailio onestatus"]


def test_carp_stops_on_a_backup_without_hanging_up(sandbox):
    tmp, bin_dir = sandbox[0], sandbox[1]
    fake_ifconfig(bin_dir, ("BACKUP", "MASTER", "MASTER"))
    sbc_conf(tmp, CARP)
    calls = run_carp(sandbox, True, "1@vtnet0")
    assert "rc kamailio onestop" in calls and "rc rtpproxy onestop" in calls
    assert not any(line.startswith("hangup.py") for line in calls)


def test_carp_ignores_other_vips_and_single_firewalls(sandbox):
    tmp, bin_dir = sandbox[0], sandbox[1]
    fake_ifconfig(bin_dir, ("BACKUP", "BACKUP", "BACKUP"))
    sbc_conf(tmp, CARP)
    assert run_carp(sandbox, True, "9@vtnet0") == []
    sbc_conf(tmp, "", ext_vip="", int_vip="")
    assert run_carp(sandbox, True, "1@vtnet0") == []


def test_carp_at_the_end_of_boot_checks_all_vips(sandbox):
    tmp, bin_dir = sandbox[0], sandbox[1]
    fake_ifconfig(bin_dir, ("MASTER", "MASTER", "MASTER"))
    sbc_conf(tmp, CARP)
    assert "rc kamailio onestart" in run_carp(sandbox, False)


# Hooks, configd, sync, model

def test_hooks_hand_the_event_to_configd_detached():
    carp = (SRC / "etc/rc.syshook.d/carp/50-sbc").read_text()
    start = (SRC / "etc/rc.syshook.d/start/50-sbc").read_text()
    assert carp.rstrip().endswith('/usr/local/sbin/configctl -dq sbc carp "${1}"')
    assert start.rstrip().endswith("/usr/local/sbin/configctl -dq sbc carp")
    actions = (SRC / "opnsense/service/conf/actions.d/actions_sbc.conf").read_text()
    block = actions[actions.index("[carp]"):]
    assert "command:/usr/local/opnsense/scripts/OPNsense/SBC/sbc.sh carp\nparameters:%s\n" in block


def test_hooks_and_carp_sh_are_executable():
    modes = subprocess.run(
        ["git", "ls-files", "-s", "src/etc/rc.syshook.d", "src/opnsense/scripts/OPNsense/SBC/carp.sh"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    found = {line.split("\t")[1]: line.split()[0] for line in modes.splitlines()}
    assert found.get("src/etc/rc.syshook.d/carp/50-sbc") == "100755"
    assert found.get("src/etc/rc.syshook.d/start/50-sbc") == "100755"
    # OPNsense's lint-exec: every file in the scripts directory.
    assert found.get("src/opnsense/scripts/OPNsense/SBC/carp.sh") == "100755"


def test_settings_sync_with_the_sbc_services():
    inc = (SRC / "etc/inc/plugins.inc.d/sbc.inc").read_text()
    body = inc[inc.index("function sbc_xmlrpc_sync()"):]
    assert "'section' => 'OPNsense.SBC'" in body
    assert "'services' => ['kamailio', 'rtpproxy', 'rtpproxy_carrier']" in body


def test_model_has_the_addresses_and_checks_them():
    xml = (MODEL / "SBC.xml").read_text()
    # 1.13.0 added them (#108); later versions keep them.
    version = re.search(r"<version>([0-9.]+)</version>", xml).group(1)
    assert tuple(map(int, version.split("."))) >= (1, 13, 0)
    for field in ("external_address", "lan_address"):
        assert re.search(rf'<{field} type="VirtualIPField">\s*<type>ipalias,carp</type>', xml), field
    assert (MODEL / "Migrations/M1_13_0.php").exists()
    php = (MODEL / "SBC.php").read_text()
    assert "$general->external_address,\n            $general->external_interface," in php
    assert "$general->lan_address,\n            $general->internal_interface," in php
    assert "The LAN address and the carrier LAN address must be different." in php
