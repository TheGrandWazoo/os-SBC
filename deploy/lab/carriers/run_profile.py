#!/usr/bin/env python3
"""Run lab carrier profiles against the SBC and check each case's result.

A profile is a folder with a ``profile.toml`` listing cases (DES-SBC-0002,
#58). For each case this copies ``carrier_sim.py`` to the lab hosts over
SSH, starts the carrier side on the SIP host, then the PBX stub on FreePBX
when the call is outbound, and compares what happened with what the case
expects:

  expect = "pass"                     every phase passes
  expect = "fail", fail = [phases]    exactly those phases fail (a known gap)
  no_bleed = true                     the attacker leg received nothing

    run_profile.py split-media ip-auth-basic
    run_profile.py split-media --case I-TRK-5 -v

Runs from the machine that runs Ansible (it needs SSH to the lab's
management addresses). Standard library only.

Exit status: 0 every case matched, 1 a case did not, 2 a profile is invalid.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

HERE = Path(__file__).resolve().parent
SIM = HERE / "carrier_sim.py"
REMOTE_SIM = "/tmp/carrier_sim.py"
SIPTOOLS = "debian@192.168.70.42"   # DES-SBC-0002 management addresses
FREEPBX = "debian@192.168.70.41"


class ProfileError(ValueError):
    pass


@dataclass
class Case:
    id: str
    title: str
    carrier: list[str]
    pbx: list[str] | None = None
    expect: str = "pass"
    fail: list[str] = field(default_factory=list)
    no_bleed: bool = False
    start_delay: float = 1.0
    timeout: float = 120.0


@dataclass
class Profile:
    name: str
    imitates: str
    cases: list[Case]


def load_profile(folder: Path) -> Profile:
    path = folder / "profile.toml"
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ProfileError(f"{path}: {e}") from e
    cases = []
    for n, raw in enumerate(data.get("case", []), 1):
        where = f"{path} case {n}"
        unknown = set(raw) - set(Case.__dataclass_fields__)
        if unknown:
            raise ProfileError(f"{where}: unknown keys {sorted(unknown)}")
        for key in ("id", "title", "carrier"):
            if key not in raw:
                raise ProfileError(f"{where}: missing {key!r}")
        for key in ("carrier", "pbx", "fail"):
            if key in raw and not (isinstance(raw[key], list) and all(isinstance(x, str) for x in raw[key])):
                raise ProfileError(f"{where}: {key!r} must be a list of strings")
        case = Case(**raw)
        if case.expect not in ("pass", "fail"):
            raise ProfileError(f"{where}: expect must be 'pass' or 'fail'")
        if (case.expect == "fail") != bool(case.fail):
            raise ProfileError(f"{where}: name the failing phases with fail = [...] exactly when expect = 'fail'")
        if not case.carrier or not case.carrier[0].startswith("carrier-"):
            raise ProfileError(f"{where}: carrier must start with a carrier role")
        if case.pbx is not None and (not case.pbx or case.pbx[0] != "pbx-call"):
            raise ProfileError(f"{where}: pbx must start with 'pbx-call'")
        if case.no_bleed and "--attacker" not in case.carrier:
            raise ProfileError(f"{where}: no_bleed needs --attacker in carrier")
        cases.append(case)
    if not cases:
        raise ProfileError(f"{path}: no [[case]] entries")
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise ProfileError(f"{path}: case ids must be unique")
    return Profile(data.get("name", folder.name), data.get("imitates", ""), cases)


# --- judging ----------------------------------------------------------------

@dataclass
class Result:
    case: Case
    matched: bool
    got: str
    carrier_out: str = ""
    pbx_out: str = ""


def failed_phases(out: str, known: list[str]) -> tuple[list[str], list[str]]:
    """Split the simulator's FAIL lines into expected phase names and others."""
    named, other = [], []
    for line in out.splitlines():
        if not line.startswith("FAIL  "):
            continue
        rest = line[6:]
        hit = next((n for n in known if rest == n or rest.startswith(n + " ")), None)
        (named if hit else other).append(hit or rest.split("  ")[0].strip())
    return named, other


def judge(case: Case, carrier_code: int, carrier_out: str,
          pbx_code: int | None = None, pbx_out: str = "") -> Result:
    if carrier_code == 2 or (case.pbx is not None and pbx_code != 0):
        return Result(case, False, "call failed", carrier_out, pbx_out)
    named, other = failed_phases(carrier_out, case.fail)
    got = "pass" if carrier_code == 0 and not named and not other else \
        "fail: " + ", ".join(named + other)
    if case.expect == "pass":
        matched = carrier_code == 0 and not named and not other
    else:
        matched = carrier_code == 1 and not other and sorted(named) == sorted(case.fail)
    if case.no_bleed:
        if "no bleed:" in carrier_out:
            got += "; no bleed"
        else:
            matched = False
            got += "; RTP BLEED" if "RTP BLEED" in carrier_out else "; no attacker report"
    return Result(case, matched, got, carrier_out, pbx_out)


def expected(case: Case) -> str:
    text = "pass" if case.expect == "pass" else "fail: " + ", ".join(case.fail)
    return text + ("; no bleed" if case.no_bleed else "")


# --- running ----------------------------------------------------------------

class Handle(Protocol):
    returncode: int | None

    def communicate(self, timeout: float | None = None) -> tuple[str, str | None]: ...
    def kill(self) -> None: ...


class Host(Protocol):
    def copy_sim(self) -> None: ...
    def start(self, argv: list[str]) -> Handle: ...


class Ssh:
    def __init__(self, target: str):
        self.target = target

    def copy_sim(self) -> None:
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", str(SIM), f"{self.target}:{REMOTE_SIM}"], check=True)

    def start(self, argv: list[str]) -> Handle:
        cmd = f"python3 {REMOTE_SIM} {shlex.join(argv)}"
        return subprocess.Popen(["ssh", "-o", "BatchMode=yes", self.target, cmd],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def finish(h: Handle, timeout: float) -> tuple[int, str]:
    try:
        out, _ = h.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        h.kill()
        out, _ = h.communicate()
        return 2, (out or "") + "\n(timed out)"
    return (h.returncode if h.returncode is not None else 2), out or ""


def run_case(case: Case, siptools: Host, pbx: Host,
             sleep: Callable[[float], None] = time.sleep) -> Result:
    carrier = siptools.start(case.carrier)
    pbx_code, pbx_out = None, ""
    if case.pbx is not None:
        sleep(case.start_delay)
        pbx_code, pbx_out = finish(pbx.start(case.pbx), case.timeout)
    carrier_code, carrier_out = finish(carrier, case.timeout)
    return judge(case, carrier_code, carrier_out, pbx_code, pbx_out)


def main(argv: list[str] | None = None, siptools: Host | None = None, pbx: Host | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("profiles", nargs="+", help="profile folders (names are looked up next to this script)")
    p.add_argument("--case", action="append", default=[], help="run only this case id (repeatable)")
    p.add_argument("--siptools", default=SIPTOOLS, help=f"SSH target of the SIP host (default {SIPTOOLS})")
    p.add_argument("--pbx", default=FREEPBX, help=f"SSH target of FreePBX (default {FREEPBX})")
    p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    p.add_argument("-v", "--verbose", action="store_true", help="print the simulator's output for every case")
    a = p.parse_args(argv)

    selected: list[tuple[Profile, Case]] = []
    try:
        for name in a.profiles:
            folder = Path(name) if Path(name).is_dir() else HERE / name
            prof = load_profile(folder)
            selected += [(prof, c) for c in prof.cases if not a.case or c.id in a.case]
    except ProfileError as e:
        print(f"invalid profile: {e}", file=sys.stderr)
        return 2
    if not selected:
        print("no cases selected", file=sys.stderr)
        return 2

    if a.dry_run:
        for prof, c in selected:
            print(f"{prof.name} {c.id}: expect {expected(c)}")
            print(f"  {a.siptools}: python3 {REMOTE_SIM} {shlex.join(c.carrier)}")
            if c.pbx is not None:
                print(f"  {a.pbx}: python3 {REMOTE_SIM} {shlex.join(c.pbx)}")
        return 0

    siptools = siptools or Ssh(a.siptools)
    pbx = pbx or Ssh(a.pbx)
    siptools.copy_sim()
    if any(c.pbx is not None for _, c in selected):
        pbx.copy_sim()

    results = []
    for prof, c in selected:
        r = run_case(c, siptools, pbx)
        results.append(r)
        print(f"{'MATCH' if r.matched else 'MISMATCH':<8} {prof.name} {c.id}: {c.title}")
        print(f"         expected {expected(c)}; got {r.got}")
        if a.verbose or not r.matched:
            for label, out in (("carrier", r.carrier_out), ("pbx", r.pbx_out)):
                if out.strip():
                    print(f"  --- {label}\n" + "\n".join("  " + line for line in out.rstrip().splitlines()))
    bad = sum(not r.matched for r in results)
    print(f"{len(results) - bad}/{len(results)} cases matched")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
