"""Tests for deploy/lab/carriers/run_profile.py, the lab carrier profile runner
(DES-SBC-0002, #58). Hosts are faked, except for one loopback call in which
the runner drives the real simulator, so its reading of the simulator's
output is checked against the real thing."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CARRIERS = ROOT / "deploy" / "lab" / "carriers"
spec = importlib.util.spec_from_file_location("run_profile", CARRIERS / "run_profile.py")
rp = importlib.util.module_from_spec(spec)
sys.modules["run_profile"] = rp
spec.loader.exec_module(rp)

PASS_OUT = "PASS  183 early    early@x got back 200/200\nPASS  200 answer   answer@x got back 200/200\n"
GAP_OUT = "FAIL  answered     rtp@x got back 0/200\nPASS  re-INVITE    reinvite@x got back 200/200\n"


class FakeHandle:
    def __init__(self, code: int, out: str, hang: bool = False):
        self.code, self.out, self.hang = code, out, hang
        self.returncode = None
        self.killed = False

    def communicate(self, timeout=None):
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("ssh", timeout)
        self.returncode = -9 if self.killed else self.code
        return self.out, None

    def kill(self):
        self.killed = True


class FakeHost:
    def __init__(self, *replies: FakeHandle):
        self.replies = list(replies)
        self.started: list[list[str]] = []
        self.copied = False

    def copy_sim(self):
        self.copied = True

    def start(self, argv):
        self.started.append(argv)
        return self.replies.pop(0)


def case(**kw) -> rp.Case:
    base = {"id": "X-1", "title": "t", "carrier": ["carrier-call", "--listen", "a:1"]}
    base.update(kw)
    return rp.Case(**base)


# --- profiles ---------------------------------------------------------------

@pytest.mark.parametrize("name", ["split-media", "ip-auth-basic"])
def test_shipped_profiles_load(name: str) -> None:
    prof = rp.load_profile(CARRIERS / name)
    assert prof.name == name and prof.cases


def test_every_profile_folder_has_a_valid_profile() -> None:
    folders = [p for p in CARRIERS.iterdir() if p.is_dir() and not p.name.startswith("__")]
    assert folders
    for folder in folders:
        rp.load_profile(folder)
        assert (folder / "README.md").is_file(), folder


def test_split_media_keeps_the_beta1_gap_as_an_expected_failure() -> None:
    cases = {c.id: c for c in rp.load_profile(CARRIERS / "split-media").cases}
    assert cases["I-TRK-6"].expect == "fail" and cases["I-TRK-6"].fail == ["answered"]
    assert cases["S-5"].no_bleed


def test_profile_arguments_are_accepted_by_the_simulator() -> None:
    sim_spec = importlib.util.spec_from_file_location("carrier_sim_args", CARRIERS / "carrier_sim.py")
    sim = importlib.util.module_from_spec(sim_spec)
    sys.modules["carrier_sim_args"] = sim   # dataclasses look their module up
    sim_spec.loader.exec_module(sim)
    seen = []
    sim_main = sim.main
    for folder in (p for p in CARRIERS.iterdir() if (p / "profile.toml").is_file()):
        for c in rp.load_profile(folder).cases:
            for argv in filter(None, (c.carrier, c.pbx)):
                # Swap the role function for a recorder: parse, don't run.
                sim.carrier_answer = sim.carrier_call = sim.pbx_call = lambda a: seen.append(a.role) or 0
                assert sim_main(argv) == 0, argv
    assert "carrier-answer" in seen and "carrier-call" in seen and "pbx-call" in seen


@pytest.mark.parametrize("toml, message", [
    ("", "no [[case]]"),
    ('[[case]]\nid="a"\ntitle="t"\n', "missing 'carrier'"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier="carrier-call"\n', "list of strings"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["pbx-call"]\n', "carrier role"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\nexpect="fail"\n', "fail = [...]"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\nfail=["x"]\n', "fail = [...]"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\nexpect="maybe"\n', "'pass' or 'fail'"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\nno_bleed=true\n', "--attacker"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\npbx=["carrier-call"]\n', "pbx-call"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\ncolour="red"\n', "unknown keys"),
    ('[[case]]\nid="a"\ntitle="t"\ncarrier=["carrier-call"]\n[[case]]\nid="a"\ntitle="u"\ncarrier=["carrier-call"]\n',
     "unique"),
    ("not = [toml", "profile.toml"),
])
def test_bad_profiles_are_refused(tmp_path: Path, toml: str, message: str) -> None:
    (tmp_path / "profile.toml").write_text(toml)
    with pytest.raises(rp.ProfileError, match=message.replace("[", r"\[").replace("]", r"\]")):
        rp.load_profile(tmp_path)


# --- judging ----------------------------------------------------------------

def test_pass_matches_pass() -> None:
    r = rp.judge(case(), 0, PASS_OUT)
    assert r.matched and r.got == "pass"


def test_unexpected_failure_is_a_mismatch() -> None:
    r = rp.judge(case(), 1, GAP_OUT)
    assert not r.matched and r.got == "fail: answered"


def test_known_gap_matches_only_the_named_phases() -> None:
    gap = case(expect="fail", fail=["answered"])
    assert rp.judge(gap, 1, GAP_OUT).matched
    # The gap was fixed: that is news, so it must not pass silently.
    assert not rp.judge(gap, 0, PASS_OUT).matched
    # A different phase failed as well.
    worse = GAP_OUT + "FAIL  re-INVITE    reinvite@x got back 0/200\n"
    r = rp.judge(gap, 1, worse)
    assert not r.matched and r.got == "fail: answered, re-INVITE"


def test_failed_call_is_a_mismatch_whatever_is_expected() -> None:
    assert rp.judge(case(), 2, "").got == "call failed"
    assert not rp.judge(case(expect="fail", fail=["answered"]), 2, "").matched
    out = case(pbx=["pbx-call"])
    assert not rp.judge(out, 0, PASS_OUT, 1, "").matched
    assert rp.judge(out, 0, PASS_OUT, 0, "").matched


def test_bleed_is_checked_when_asked() -> None:
    c = case(carrier=["carrier-call", "--attacker", "z"], no_bleed=True)
    ok = PASS_OUT + "INFO  attacker     sent 9, received 0: no bleed: the attacker received nothing\n"
    bled = PASS_OUT + "INFO  attacker     sent 9, received 4: RTP BLEED: the attacker received call audio\n"
    assert rp.judge(c, 0, ok).matched
    r = rp.judge(c, 0, bled)
    assert not r.matched and "RTP BLEED" in r.got
    assert not rp.judge(c, 0, PASS_OUT).matched


# --- running ----------------------------------------------------------------

def test_outbound_case_starts_the_carrier_before_the_pbx() -> None:
    sip, pbx = FakeHost(FakeHandle(0, PASS_OUT)), FakeHost(FakeHandle(0, ""))
    delays = []
    c = case(carrier=["carrier-answer"], pbx=["pbx-call"], start_delay=0.5)
    r = rp.run_case(c, sip, pbx, sleep=delays.append)
    assert r.matched
    assert sip.started == [["carrier-answer"]] and pbx.started == [["pbx-call"]] and delays == [0.5]


def test_inbound_case_does_not_touch_the_pbx() -> None:
    sip, pbx = FakeHost(FakeHandle(0, PASS_OUT)), FakeHost()
    assert rp.run_case(case(), sip, pbx, sleep=lambda s: None).matched
    assert pbx.started == []


def test_hung_side_is_killed_and_counts_as_a_failed_call() -> None:
    h = FakeHandle(0, "partial", hang=True)
    r = rp.run_case(case(timeout=0.1), FakeHost(h), FakeHost(), sleep=lambda s: None)
    assert h.killed and r.got == "call failed" and "timed out" in r.carrier_out


def test_main_reports_and_sets_exit_status(capsys: pytest.CaptureFixture[str]) -> None:
    sip = FakeHost(FakeHandle(0, PASS_OUT), FakeHandle(1, GAP_OUT))
    pbx = FakeHost(FakeHandle(0, ""))
    code = rp.main(["split-media", "--case", "I-TRK-5", "--case", "I-TRK-6"], siptools=sip, pbx=pbx)
    out = capsys.readouterr().out
    assert code == 0, out
    assert sip.copied and pbx.copied
    assert "MATCH    split-media I-TRK-6" in out and "2/2 cases matched" in out

    sip = FakeHost(FakeHandle(1, GAP_OUT))
    code = rp.main(["ip-auth-basic", "--case", "I-TRK-1"], siptools=sip, pbx=FakeHost())
    out = capsys.readouterr().out
    assert code == 1 and "MISMATCH" in out and "--- carrier" in out


def test_main_copies_to_the_pbx_only_when_a_case_needs_it() -> None:
    sip, pbx = FakeHost(FakeHandle(0, PASS_OUT)), FakeHost()
    assert rp.main(["ip-auth-basic", "--case", "I-TRK-1"], siptools=sip, pbx=pbx) == 0
    assert sip.copied and not pbx.copied


def test_main_refuses_bad_input(tmp_path: Path) -> None:
    (tmp_path / "profile.toml").write_text("")
    assert rp.main([str(tmp_path)], siptools=FakeHost(), pbx=FakeHost()) == 2
    assert rp.main(["split-media", "--case", "NOPE"], siptools=FakeHost(), pbx=FakeHost()) == 2


def test_dry_run_runs_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    sip = FakeHost()
    assert rp.main(["split-media", "--dry-run"], siptools=sip, pbx=FakeHost()) == 0
    assert not sip.copied and sip.started == []
    assert "carrier-answer --listen 198.51.100.10:5060" in capsys.readouterr().out


# --- the real simulator, on loopback ----------------------------------------

class LocalHost:
    """Runs the simulator here instead of over SSH."""

    def copy_sim(self):
        pass

    def start(self, argv):
        return subprocess.Popen([sys.executable, str(CARRIERS / "carrier_sim.py"), *argv],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs 127.0.0.x aliases (Linux)")
def test_runner_reads_the_real_simulator() -> None:
    # The PBX stub calls the carrier directly (no SBC), with media moving at
    # 183, 200 and re-INVITE, as in test_carrier_sim's loopback call.
    c = rp.Case(
        id="LOOP-1", title="loopback",
        carrier=["carrier-answer", "--listen", "127.0.0.10:25160", "--early", "127.0.0.13",
                 "--answer", "127.0.0.14", "--reinvite", "127.0.0.15", "--phase", "0.6",
                 "--timeout", "10", "--media-port", "31000"],
        pbx=["pbx-call", "--listen", "127.0.0.20:25190", "--sbc", "127.0.0.10:25160",
             "--duration", "10", "--timeout", "10", "--media-port", "41000"],
        start_delay=0.3, timeout=30)
    r = rp.run_case(c, LocalHost(), LocalHost())
    assert r.matched, r.carrier_out + r.pbx_out
    # And the same output judged as a known gap is a mismatch: the runner
    # really sees which phases passed.
    assert not rp.judge(rp.Case(**{**c.__dict__, "expect": "fail", "fail": ["200 answer"]}),
                        0, r.carrier_out).matched
