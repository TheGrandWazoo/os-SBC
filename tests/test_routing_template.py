"""In-dialog routing from the WAN (DES-SBC-0001 section 4.2).

#122: a phone with an outbound proxy set sends its ACK for the PBX's 401
with our Route and the original R-URI. That ACK must go to tm, which
absorbs it, and must never be answered; anything else from the WAN inside
a dialog that doesn't go to the PBX still gets 403. The behaviour itself
is I-SEC-11 in the CI service test.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "src/opnsense/service/templates/OPNsense/SBC/kamailio.cfg"


def withindlg() -> str:
    text = TEMPLATE.read_text()
    match = re.search(r"^route\[WITHINDLG\] \{\n(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    assert match, "route[WITHINDLG] not found"
    return match.group(1)


def wan_check() -> str:
    body = withindlg()
    start = body.index('if ($var(nh) != "{{ pbx_ip }}") {')
    return body[start:body.index("} else {", start)]


def test_ack_towards_another_host_goes_to_tm_and_is_never_answered():
    check = wan_check()
    ack = check[check.index('if (is_method("ACK")) {'):check.index('xlog("L_WARN", "os-sbc: in-dialog $rm')]
    assert "t_check_trans();" in ack
    assert "exit;" in ack
    assert "sl_send_reply" not in ack
    assert "t_relay" not in ack and "route(RELAY)" not in ack


def test_other_methods_towards_another_host_still_get_403():
    check = wan_check()
    assert check.index('if (is_method("ACK")) {') < check.index('sl_send_reply("403", "Forbidden");')
    assert 'os-sbc: in-dialog $rm from $si:$sp towards $var(nh) refused' in check


# --- #131: Contact parameter rewrites never feed re.subst an empty string ----


def test_contact_parameter_rewrites_use_the_sentinel():
    text = TEMPLATE.read_text()
    # The old chained form failed (ERROR lval_assign) when a step left "".
    assert "{uri.params}{re.subst" not in text
    assert text.count('$var(ps) = "x;" + $(var(cu){uri.params});') == 2
    assert text.count("if ($(var(cu){uri.params}{s.len}) > 0) {") == 2
    assert text.count('if ($var(ps) != "x") {') == 2
    assert text.count("$vn(up) = $(var(ps){s.substr,2,0});") == 2
