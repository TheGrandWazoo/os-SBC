"""The carrier LAN address rule lives in the settings controller (#186).

OPNsense saves the model after its migrations, with the model's own
validation. An install upgraded from the trunk port has enabled trunks and
no carrier LAN address yet, so a model rule "an enabled trunk needs the
address" refused that save: the settings stayed on model 1.11.0 with an
error in the system log on every install. The rule now runs only on an
admin's saves, in SettingsController::validate(), which the settings form
(setAction) and the trunk dialog (add and set) go through. CI has no
OPNsense runtime for PHP, so this checks the source; the lab check is on
#186.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "src/opnsense/mvc/app/models/OPNsense/SBC/SBC.php"
CONTROLLER = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/SBC/Api/SettingsController.php"
FORMS = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/SBC/forms"

FORM_MESSAGE = "Enabled trunks need a carrier LAN address: carrier calls reach the PBX from it."
TRUNK_MESSAGE = "Set the carrier LAN address under General, PBX, before enabling a trunk."


def _validate() -> str:
    match = re.search(
        r"protected function validate\(\$node = null, \$prefix = null, \$validateFullModel = false\)\n"
        r"    \{\n(.*?)\n    \}\n",
        CONTROLLER.read_text(),
        re.DOTALL,
    )
    assert match, "SettingsController::validate() not found"
    return match.group(1)


def test_the_model_no_longer_refuses_an_enabled_trunk_without_the_address():
    text = MODEL.read_text()
    assert FORM_MESSAGE not in text and TRUNK_MESSAGE not in text
    # The address that is set must still be a virtual IP on the internal
    # interface: that check stays in the model.
    assert "Choose a virtual IP on the internal interface as the carrier LAN address." in text


def test_the_controller_refuses_it_on_the_form_and_in_the_trunk_dialog():
    body = _validate()
    assert body.lstrip().startswith("$result = parent::validate($node, $prefix, $validateFullModel);")
    assert FORM_MESSAGE in body and TRUNK_MESSAGE in body
    assert "static::$internalModelName . '.pbx.carrier_address'" in body
    assert "'trunk.enabled'" in body
    # Nothing is refused once an address is set.
    assert "if ((string)$mdl->pbx->carrier_address !== '') {\n            return $result;" in body


def test_the_messages_land_on_fields_the_forms_have():
    general = (FORMS / "general.xml").read_text()
    trunk = (FORMS / "dialogTrunk.xml").read_text()
    assert "<id>sbc.pbx.carrier_address</id>" in general
    assert "<id>trunk.enabled</id>" in trunk
