"""Settings page layout (#153, RES-SBC-0011 F-23 to F-28).

The settings model is shown as three forms, one per tab (General, Security,
Dialling), plus the trunk dialog. These tests keep the decided layout:
every setting on exactly one form, the agreed fields advanced, emergency
settings never advanced, and help short and free of ADR references.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MVC = ROOT / "src/opnsense/mvc/app"
FORMS = MVC / "controllers/OPNsense/SBC/forms"
MODEL = MVC / "models/OPNsense/SBC/SBC.xml"
TABS = ("general", "security", "dialling")

# Settings the admin sees on the tabs. outbound_block is the kill switch,
# which has its own buttons (DES-SBC-0004 section 6).
NOT_ON_A_TAB = {"sbc.general.outbound_block"}

ADVANCED = {
    "sbc.general.advertised_address", "sbc.general.sip_port",
    "sbc.general.rtp_port_min", "sbc.general.rtp_port_max",
    # The carrier media relay (#107) is for unusual carriers only.
    "sbc.general.carrier_rtp_port_min", "sbc.general.carrier_rtp_port_max",
    "sbc.pbx.port",
    "sbc.security.auth_fail_window", "sbc.security.flood_limit", "sbc.security.scanner_agents",
    "sbc.security.ban_burst", "sbc.security.auth_burst",
    "trunk.warn_percent", "trunk.allow_premium", "trunk.media_networks",
    # SIP over TLS (#105): the standard port, and the certificate check,
    # which only an unusual carrier needs turned off.
    "sbc.general.tls_port", "trunk.tls_verify",
    # The HA addresses (#108) are for a CARP pair only.
    "sbc.general.external_address", "sbc.general.lan_address",
    # Trunk health (#188): the timing, and the qualify answer for a PBX
    # that honours 503. The gating switch itself stays visible.
    "sbc.general.health_interval", "sbc.general.health_down_after", "sbc.general.health_up_after",
    "sbc.general.health_qualify_down",
}


def fields(form: str) -> list[ET.Element]:
    return ET.parse(FORMS / f"{form}.xml").getroot().findall("field")


def ids(form: str) -> list[str]:
    return [f.findtext("id") for f in fields(form) if f.findtext("id")]


def model_settings() -> set[str]:
    root = ET.parse(MODEL).getroot().find("items")
    return {f"sbc.{group.tag}.{leaf.tag}" for group in root if group.tag in ("general", "pbx", "security")
            for leaf in group}


def test_every_setting_is_on_exactly_one_tab():
    placed = [i for tab in TABS for i in ids(tab)]
    assert len(placed) == len(set(placed)), "a setting is on two tabs"
    assert set(placed) == model_settings() - NOT_ON_A_TAB


def test_each_tab_holds_its_own_settings():
    assert all(i.startswith(("sbc.general.", "sbc.pbx.")) for i in ids("general"))
    assert all(i.startswith("sbc.security.") for i in ids("security"))
    assert set(ids("dialling")) == {"sbc.general.numbering_plan", "sbc.general.emergency_numbers",
                                    "sbc.general.emergency_alert"}


def test_general_follows_setup_order():
    headers = [f.findtext("label") for f in fields("general") if f.findtext("type") == "header"]
    assert headers == ["Network", "SIP over TLS", "PBX", "Trunk health", "Media relay"]
    general = ids("general")
    assert general[0] == "sbc.general.enabled"
    # The firewall switch covers SIP too, so it sits with Network.
    assert general.index("sbc.general.firewall_rules") < general.index("sbc.pbx.address")


def test_security_and_dialling_blocks():
    def headers(form):
        return [f.findtext("label") for f in fields(form) if f.findtext("type") == "header"]
    assert headers("security") == ["Brute-force protection", "Flood and scanners", "Remote phones",
                                   "Alert thresholds"]
    assert headers("dialling") == ["Numbering", "Emergency"]


def test_advanced_fields_are_the_agreed_ones():
    advanced = {f.findtext("id") for form in (*TABS, "dialogTrunk") for f in fields(form)
                if f.findtext("id") and f.findtext("advanced") == "true"}
    assert advanced == ADVANCED
    # Kept visible on purpose: turning the firewall rules off is dangerous,
    # and emergency settings must never hide.
    for form in ("general", "dialling"):
        for f in fields(form):
            if f.findtext("id") in ("sbc.general.firewall_rules", "sbc.general.emergency_numbers",
                                    "sbc.general.emergency_alert"):
                assert f.findtext("advanced") != "true"


def test_help_is_short_and_cites_no_adr():
    for form in (*TABS, "dialogTrunk"):
        for f in fields(form):
            text = f.findtext("help") or ""
            assert not re.search(r"\b(ADR|DES|RES|FR|NFR)-", text), (form, f.findtext("id"))
            assert "below" not in text and "above" not in text, (form, f.findtext("id"))
            # Sentences end with ". " or at the end; "e.g." style dots don't occur.
            sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
            assert len(sentences) <= 2, (form, f.findtext("id"), text)


def test_enable_is_the_one_word_for_switching_on():
    labels = {f.findtext("id"): f.findtext("label") for form in (*TABS, "dialogTrunk") for f in fields(form)}
    assert labels["sbc.general.enabled"] == "Enable"
    assert labels["trunk.enabled"] == "Enable"


def test_view_has_the_four_tabs_and_saves_every_form():
    view = (MVC / "views/OPNsense/SBC/index.volt").read_text()
    assert re.findall(r'href="#(\w+)">', view) == ["general", "trunks", "security", "dialling"]
    for form in TABS:
        assert f"'id': 'frm_{form}'" in view
        assert f"'frm_{form}': '/api/sbc/settings/get'" in view
    assert "const forms = ['frm_general', 'frm_security', 'frm_dialling'];" in view
    # The tab named in the URL opens, so the Trunks menu entry works.
    assert "$(window).on('hashchange', showTabFromHash);" in view
    controller = (MVC / "controllers/OPNsense/SBC/IndexController.php").read_text()
    for form in TABS:
        assert f"$this->getForm('{form}')" in controller
