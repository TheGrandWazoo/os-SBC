"""Apply rebuilds cron (#173).

OPNsense collects the plugins' cron jobs (sbc_cron(), the hourly
reload_tls job of ADR-SBC-0021 D-5) only when cron is rebuilt. CI has no
OPNsense core to run the controller, so this checks the source: the
service controller's reconfigure (Apply) must call the parent and then
"cron restart". The lab check is in I-SEC-12.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTROLLER = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/SBC/Api/ServiceController.php"
PLUGIN = ROOT / "src/etc/inc/plugins.inc.d/sbc.inc"


def _method(source: str, name: str) -> str:
    match = re.search(r"public function " + name + r"\(\)\s*\{(.*?)\n    \}", source, re.DOTALL)
    assert match, f"{name} not found"
    return match.group(1)


def test_apply_rebuilds_cron_after_applying_the_settings():
    body = _method(CONTROLLER.read_text(), "reconfigureAction")
    parent = body.find("parent::reconfigureAction()")
    cron = body.find("configdRun('cron restart', true)")
    assert parent != -1, "reconfigure no longer calls the parent"
    assert cron > parent, "cron must be rebuilt after the settings are applied"


def test_the_cron_job_still_depends_on_tls():
    body = re.search(r"function sbc_cron\(\)\s*\{(.*?)\n\}", PLUGIN.read_text(), re.DOTALL)
    assert body, "sbc_cron() not found"
    assert "tls_enabled" in body.group(1)
    assert "configctl sbc reload_tls" in body.group(1)
