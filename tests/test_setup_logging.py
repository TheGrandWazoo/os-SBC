"""setup.sh and sbc.sh messages reach the SBC log (#185).

configd runs start, restart and reload as script actions, which drop their
output, so a message on stderr alone reached no one: an SBC that refused to
start gave no reason. Every message goes through say(), which writes it to
stderr and to syslog as "os-sbc" on local0, like tls.py and restart.py.
The behaviour on FreeBSD is I-SVC-8 in the CI service test.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "src/opnsense/scripts/OPNsense/SBC"
SETUP = SCRIPTS / "setup.sh"
SBC = SCRIPTS / "sbc.sh"


def _say(script: Path) -> str:
    match = re.search(r"^say\(\)\n\{\n.*?^\}\n", script.read_text(), re.MULTILINE | re.DOTALL)
    assert match, f"say() not found in {script.name}"
    return match.group(0)


def test_no_message_goes_to_stderr_alone():
    # A raw `echo "os-sbc: ..." >&2` would bring #185 back. Only say()
    # itself writes one; sbc.sh's usage line and the Kamailio check output
    # it logs line by line are the other stderr writes.
    for script in (SETUP, SBC):
        text = script.read_text()
        raw = re.findall(r'^\s*echo "os-sbc: .*>&2$', text, re.MULTILINE)
        assert raw == ['    echo "os-sbc: $*" >&2'], (script.name, raw)


def test_setup_refusals_are_errors_and_notices_are_warnings():
    text = SETUP.read_text()
    calls = re.findall(r'say (\w+) "(.*)"', text)
    # Plus the start line, logged on its own. #108 added the chosen-address,
    # CARP-list and not-on-interface refusals and the CARP backup warning.
    assert len(calls) == 14
    for level, message in calls:
        if "not starting" in message or "missing" in message:
            assert level == "err", message
    notice = ("trunks are enabled but no carrier LAN address is set; carrier calls are refused "
              "until it is set under Services > SBC > Settings")
    assert ("warning", notice) in calls


def test_the_start_line_is_printed_and_logged_once():
    text = SETUP.read_text()
    assert text.count('echo "os-sbc: ${SUMMARY}"') == 1
    assert text.count('logger -t os-sbc -p local0.notice "os-sbc: ${SUMMARY}"') == 1


def test_say_writes_stderr_and_syslog_and_never_fails(tmp_path):
    for script in (SETUP, SBC):
        # A stand-in logger records its arguments, then fails: say() must
        # still succeed, as at boot before syslog is up.
        logger = tmp_path / "logger"
        record = tmp_path / f"{script.name}.log"
        logger.write_text(f'#!/bin/sh\nprintf "%s|" "$@" >> "{record}"\nexit 1\n')
        logger.chmod(0o755)
        body = _say(script) + 'set -eu\nsay err "refused: no address"\necho done\n'
        env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
        out = subprocess.run(["sh", "-c", body], capture_output=True, text=True, env=env, check=True)
        assert out.stdout == "done\n"
        assert out.stderr == "os-sbc: refused: no address\n"
        assert record.read_text() == "-t|os-sbc|-p|local0.err|os-sbc: refused: no address|"
