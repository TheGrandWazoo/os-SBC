"""T-TLS-1 to T-TLS-6: tls.py, the SBC's certificate export, checks and reload (#105, ADR-SBC-0021).

Certificates are made with the openssl CLI in a temporary directory; the
tests are skipped where openssl is missing. Nothing is sent to a Kamailio:
reload() gets a stand-in rpc.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src/opnsense/scripts/OPNsense/SBC"))

import live
import tls

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI not installed")

UUID_A = "2f6c4ad2-1b9e-4c55-9a1e-0b2a7d1c3e40"
UUID_B = "8d1e2b3c-4f5a-4b6c-8d7e-9f0a1b2c3d4e"


def openssl(*args: str, cwd: Path) -> None:
    subprocess.run(["openssl", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture(scope="module")
def pki(tmp_path_factory) -> dict[str, bytes]:
    """A CA, a server certificate it signed, the server key, and a stranger's key."""
    d = tmp_path_factory.mktemp("pki")
    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
            "-keyout", "ca.key", "-out", "ca.crt", "-days", "30", "-subj", "/CN=Lab CA", cwd=d)
    openssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
            "-keyout", "sbc.key", "-out", "sbc.csr", "-subj", "/CN=sbc.example.net", cwd=d)
    openssl("x509", "-req", "-in", "sbc.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
            "-CAcreateserial", "-out", "sbc.crt", "-days", "20", cwd=d)
    openssl("genpkey", "-algorithm", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-out", "other.key", cwd=d)
    return {name: (d / name).read_bytes() for name in ("ca.crt", "sbc.crt", "sbc.key", "other.key")}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def config(pki: dict[str, bytes], trunks: str = "", key: bytes | None = None) -> ET.Element:
    """A config.xml with the CA, the SBC certificate (refid sbc1) and trunks."""
    key = pki["sbc.key"] if key is None else key
    return ET.fromstring(f"""<opnsense>
  <ca><refid>ca1</refid><descr>Lab CA</descr><crt>{b64(pki["ca.crt"])}</crt></ca>
  <cert><refid>sbc1</refid><descr>SBC</descr><caref>ca1</caref>
    <crt>{b64(pki["sbc.crt"])}</crt><prv>{b64(key)}</prv></cert>
  <cert><refid>nokey</refid><descr>No key</descr><crt>{b64(pki["sbc.crt"])}</crt></cert>
  <OPNsense><SBC><trunks>{trunks}</trunks></SBC></OPNsense>
</opnsense>""")


def trunk(uuid: str, address: str, transport: str = "tls", verify: str = "1", enabled: str = "1",
          port: str = "") -> str:
    return (f'<trunk uuid="{uuid}"><enabled>{enabled}</enabled><address>{address}</address>'
            f"<port>{port}</port><transport>{transport}</transport><tls_verify>{verify}</tls_verify></trunk>")


CONF = {"SBC_ENABLED": "1", "SBC_TLS": "1", "SBC_TLS_CERT": "sbc1"}


@pytest.fixture
def env(tmp_path, monkeypatch, pki) -> dict[str, Path]:
    """Paths in a temporary directory, a CA bundle, and the log captured."""
    bundle = tmp_path / "cert.pem"
    bundle.write_bytes(pki["ca.crt"] + b"not a certificate\n" + pki["sbc.crt"])
    module = tmp_path / "tls.so"
    module.write_bytes(b"\x7fELF ... verify_server_name ...")
    monkeypatch.setattr(tls, "CA_BUNDLES", (str(bundle),))
    monkeypatch.setattr(tls, "WARNED", str(tmp_path / "warned"))
    monkeypatch.setattr(tls, "SETUP_STATE", str(tmp_path / "setup-state"))
    monkeypatch.setattr(tls, "TLS_DIR", str(tmp_path / "tls"))
    lines: list[str] = []
    monkeypatch.setattr(tls, "log", lambda line, priority=0: lines.append(line))
    return {"dir": tmp_path / "tls", "module": module, "bundle": bundle, "log": lines}


# --- T-TLS-1: the certificate checks ----------------------------------------


def test_good_certificate_passes(pki) -> None:
    expires = tls.check("SBC", pki["sbc.crt"], pki["sbc.key"])
    assert expires > 0


def test_expired_and_not_yet_valid(pki) -> None:
    expires = tls.check("SBC", pki["sbc.crt"], pki["sbc.key"])
    with pytest.raises(tls.TlsError, match=r'certificate "SBC" expired \d{4}-\d\d-\d\d'):
        tls.check("SBC", pki["sbc.crt"], pki["sbc.key"], now=expires + 1)
    with pytest.raises(tls.TlsError, match="is not valid until"):
        tls.check("SBC", pki["sbc.crt"], pki["sbc.key"], now=0)


def test_key_that_does_not_match(pki) -> None:
    with pytest.raises(tls.TlsError, match="does not match its private key"):
        tls.check("SBC", pki["sbc.crt"], pki["other.key"])


def test_unreadable_certificate_and_key(pki) -> None:
    with pytest.raises(tls.TlsError, match="cannot be read"):
        tls.check("SBC", b"not a certificate", pki["sbc.key"])
    with pytest.raises(tls.TlsError, match="private key that cannot be read"):
        tls.check("SBC", pki["sbc.crt"], b"not a key")


# --- T-TLS-2: export from System > Trust ------------------------------------


def test_certificate_with_its_chain(pki) -> None:
    descr, crt, prv, ca = tls.certificate(config(pki), "sbc1")
    assert descr == "SBC"
    assert crt == pki["sbc.crt"] and prv == pki["sbc.key"]
    assert ca.strip() == pki["ca.crt"].strip()


@pytest.mark.parametrize(("refid", "message"), [
    ("", "no certificate is chosen"),
    ("gone", "no longer in System > Trust"),
    ("nokey", 'certificate "No key" has no private key'),
    ("bad\nid", "no certificate is chosen"),
])
def test_certificate_problems(pki, refid: str, message: str) -> None:
    with pytest.raises(tls.TlsError, match=message):
        tls.certificate(config(pki), refid)


def test_chain_stops_at_a_loop(pki) -> None:
    root = ET.fromstring(f"""<opnsense>
  <ca><refid>a</refid><caref>b</caref><crt>{b64(pki["ca.crt"])}</crt></ca>
  <ca><refid>b</refid><caref>a</caref><crt>{b64(pki["ca.crt"])}</crt></ca></opnsense>""")
    assert tls.chain(root, "a").count(b"BEGIN CERTIFICATE") == 2


# --- T-TLS-3: tls.cfg ---------------------------------------------------------


def test_tls_trunks_only_enabled_tls_and_clean(pki) -> None:
    root = config(pki, trunk(UUID_A, "SIP.Carrier.example") + trunk(UUID_B, "203.0.113.9", verify="0", port="5062")
                  + trunk(UUID_A, "udp.example", transport="udp") + trunk(UUID_A, "off.example", enabled="0")
                  + trunk(UUID_A, "bad host\nserver_name = evil") + trunk("not-a-uuid", "x.example"))
    assert tls.tls_trunks(root) == [
        {"uuid": UUID_A, "address": "sip.carrier.example", "port": "5061", "verify": "yes"},
        {"uuid": UUID_B, "address": "203.0.113.9", "port": "5062", "verify": "no"},
    ]


def test_tls_cfg_profiles() -> None:
    text = tls.tls_cfg([{"uuid": UUID_A, "address": "sip.carrier.example", "port": "5061", "verify": "yes"},
                        {"uuid": UUID_B, "address": "203.0.113.9", "port": "5062", "verify": "no"}],
                       name_check=True, tls_dir="/t")
    sections = text.split("\n\n")
    server = next(s for s in sections if "[server:default]" in s)
    assert "method = TLSv1.2+" in server
    assert "certificate = /t/server.pem" in server and "private_key = /t/server.key" in server
    assert "require_certificate = no" in server
    assert "cipher_list = ECDHE-ECDSA-AES128-GCM-SHA256:" in server and "CBC" not in text
    default = next(s for s in sections if "[client:default]" in s)
    for line in ("verify_certificate = yes", "require_certificate = yes", "verify_server_name = yes",
                 "ca_path = /t/ca"):
        assert line in default
    a, b = (s for s in sections if "[client:any]" in s)
    assert f"server_id = {UUID_A}" in a and "server_name = sip.carrier.example" in a
    assert "verify_certificate = yes" in a and "verify_server_name = yes" in a
    assert f"server_id = {UUID_B}" in b and "verify_certificate = no" in b
    assert "require_certificate = no" in b and "verify_server_name = no" in b


def test_tls_cfg_without_name_check() -> None:
    text = tls.tls_cfg([{"uuid": UUID_A, "address": "a.example", "port": "5061", "verify": "yes"}],
                       name_check=False, tls_dir="/t")
    assert "verify_server_name" not in text


def test_name_check_support_is_read_from_the_module(tmp_path) -> None:
    patched, plain = tmp_path / "a.so", tmp_path / "b.so"
    patched.write_bytes(b"...verify_server_name...")
    plain.write_bytes(b"...verify_certificate...")
    assert tls.name_check_supported(str(patched))
    assert not tls.name_check_supported(str(plain))
    assert not tls.name_check_supported(str(tmp_path / "missing.so"))


# --- T-TLS-4: setup ------------------------------------------------------------


def test_setup_installs_files_and_turns_tls_on(pki, env) -> None:
    root = config(pki, trunk(UUID_A, "sip.carrier.example"))
    assert tls.setup(CONF, root, module=str(env["module"])) == ["#!define SBC_TLS",
                                                                "#!define SBC_TLS_NAMECHECK"]
    files = {p.name: p for p in env["dir"].iterdir()}
    assert set(files) == {"server.pem", "server.key", "tls.cfg", "ca"}
    assert files["server.pem"].read_bytes().count(b"BEGIN CERTIFICATE") == 2  # with its CA
    for name in ("server.pem", "server.key", "tls.cfg"):
        assert stat.S_IMODE(files[name].stat().st_mode) == 0o640
    assert stat.S_IMODE(env["dir"].stat().st_mode) == 0o750
    assert f"ca_path = {env['dir'] / 'ca'}" in files["tls.cfg"].read_text()
    # One file per readable certificate in the bundle, named by subject hash.
    names = sorted(p.name for p in files["ca"].iterdir() if not p.name.startswith("."))
    assert len(names) == 2 and all(re.fullmatch(r"[0-9a-f]{8}\.0", n) for n in names)
    assert stat.S_IMODE(files["ca"].stat().st_mode) == 0o750
    # The test certificate expires in 20 days: no warning yet.
    assert env["log"] == []


def test_setup_with_a_bad_certificate_leaves_tls_off(pki, env) -> None:
    assert tls.setup(CONF, config(pki), module=str(env["module"]))
    assert (env["dir"] / "tls.cfg").exists()
    assert tls.setup(CONF, config(pki, key=pki["other.key"]), module=str(env["module"])) == []
    assert not (env["dir"] / "tls.cfg").exists()
    assert env["log"] == [('os-sbc: TLS certificate "SBC" does not match its private key;'
                           " TLS listener off, plain SIP still up")]


def test_setup_with_tls_off(pki, env) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    assert tls.setup(CONF | {"SBC_TLS": "0"}, config(pki), module=str(env["module"])) == []
    assert not (env["dir"] / "tls.cfg").exists()
    assert tls.setup(CONF | {"SBC_ENABLED": "0"}, config(pki), module=str(env["module"])) == []


def test_setup_without_the_name_check_warns_for_checked_trunks(pki, env) -> None:
    plain = env["module"].with_name("plain.so")
    plain.write_bytes(b"no such option")
    out = tls.setup(CONF, config(pki, trunk(UUID_A, "sip.carrier.example")), module=str(plain))
    assert out == ["#!define SBC_TLS"]
    assert any("cannot check carrier certificate names" in line for line in env["log"])
    env["log"].clear()
    tls.setup(CONF, config(pki, trunk(UUID_A, "sip.carrier.example", verify="0")), module=str(plain))
    assert env["log"] == []


def test_setup_without_a_ca_bundle(pki, env, monkeypatch) -> None:
    monkeypatch.setattr(tls, "CA_BUNDLES", ("/nonexistent/cert.pem",))
    assert tls.setup(CONF, config(pki), module=str(env["module"])) == []
    assert "no CA bundle" in env["log"][0]


def test_setup_logs_a_refusal_once_until_it_changes(pki, env) -> None:
    bad = config(pki, key=pki["other.key"])
    assert tls.setup(CONF, bad, module=str(env["module"])) == []
    assert len(env["log"]) == 1
    # setup.sh runs tls.py setup twice per sbc reload; the same refusal must
    # not be logged again (#174).
    assert tls.setup(CONF, bad, module=str(env["module"])) == []
    assert len(env["log"]) == 1
    # A good certificate clears the recorded refusal, so a later one logs again.
    assert tls.setup(CONF, config(pki), module=str(env["module"]))
    env["log"].clear()
    assert tls.setup(CONF, bad, module=str(env["module"])) == []
    assert len(env["log"]) == 1


# --- T-TLS-5: reload -----------------------------------------------------------


class Rpc:
    def __init__(self, fail: bool = False):
        self.calls: list[tuple] = []
        self.fail = fail

    def __call__(self, method, params=(), allowed=None):
        self.calls.append((method, params, allowed))
        if self.fail:
            raise live.Unavailable("error reply")
        return {}


def run_reload(pki, env, root=None, rpc=None, on=True, running=True):
    waits: list[int] = []
    out = tls.reload(CONF, config(pki) if root is None else root, rpc=rpc or Rpc(),
                     module=str(env["module"]), running=running, on=on,
                     restart_wait=lambda: waits.append(1))
    return out, waits


def test_reload_does_nothing_when_unchanged(pki, env) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    rpc = Rpc()
    assert run_reload(pki, env, rpc=rpc) == ("unchanged", [])
    assert rpc.calls == []


def test_reload_after_renewal_keeps_calls(pki, env) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    (env["dir"] / "server.pem").write_bytes(b"the old certificate")
    rpc = Rpc()
    assert run_reload(pki, env, rpc=rpc) == ("reloaded", [])
    assert rpc.calls == [("tls.reload", (), {("tls.reload", ())})]
    assert (env["dir"] / "server.pem").read_bytes().startswith(pki["sbc.crt"].strip())
    assert env["log"][-1] == 'os-sbc: TLS certificate "SBC" reloaded; open connections and calls kept'


def test_reload_failure_is_an_alert(pki, env) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    (env["dir"] / "server.pem").write_bytes(b"old")
    assert run_reload(pki, env, rpc=Rpc(fail=True))[0] == "reload failed"
    assert env["log"][-1].startswith("os-sbc ALERT tls-reload:")


def test_good_certificate_after_a_bad_one_asks_for_a_restart(pki, env) -> None:
    assert tls.setup(CONF, config(pki, key=pki["other.key"]), module=str(env["module"])) == []
    out, waits = run_reload(pki, env, on=False)
    assert (out, waits) == ("restart pending", [1])
    assert (env["dir"] / "tls.cfg").exists()  # so restart.py sees the SBC as stale


def test_bad_renewal_keeps_the_certificate_in_use(pki, env) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    before = (env["dir"] / "server.pem").read_bytes()
    out, waits = run_reload(pki, env, root=config(pki, key=pki["other.key"]))
    assert (out, waits) == ("kept", [])
    assert (env["dir"] / "server.pem").read_bytes() == before
    assert (env["dir"] / "tls.cfg").exists()
    assert "keeping the certificate in use" in env["log"][-1]


def test_installed_certificate_expired_turns_tls_off_at_the_next_restart(pki, env, monkeypatch) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    expires = tls.check("SBC", pki["sbc.crt"], pki["sbc.key"])
    real = tls.check
    monkeypatch.setattr(tls, "check", lambda d, c, k, now=None: real(d, c, k, now=expires + 1))
    out, waits = run_reload(pki, env)
    assert (out, waits) == ("off", [1])
    assert not (env["dir"] / "tls.cfg").exists()
    assert env["log"][-1].startswith("os-sbc ALERT tls-certificate:")


def test_reload_with_tls_off_or_sbc_stopped(pki, env) -> None:
    assert tls.reload(CONF | {"SBC_TLS": "0"}, config(pki)) == "tls off"
    out, waits = run_reload(pki, env, running=False)
    assert (out, waits) == ("installed", [])


# --- T-TLS-6: the expiry warning ------------------------------------------------


def test_expiry_warning_once_a_day(env) -> None:
    now = 1_800_000_000
    assert not tls.warn_expiry("SBC", now + 15 * 86400, now=now)
    assert tls.warn_expiry("SBC", now + 3 * 86400, now=now)
    assert not tls.warn_expiry("SBC", now + 3 * 86400, now=now + 3600)
    assert tls.warn_expiry("SBC", now + 3 * 86400, now=now + 86400)
    assert env["log"][0].startswith('os-sbc: TLS certificate "SBC" expires in 3 days')


def test_sbc_conf_and_listener(tmp_path) -> None:
    conf = tmp_path / "sbc.conf"
    conf.write_text("SBC_ENABLED=1\nSBC_TLS=1\nSBC_TLS_CERT='abc123'\nnot a line\nlower=1\n")
    assert tls.sbc_conf(str(conf)) == {"SBC_ENABLED": "1", "SBC_TLS": "1", "SBC_TLS_CERT": "abc123"}
    # Double quotes, as a hand-written file (and CI's) has them, read as sh
    # reads them; two words or broken quoting give an empty value.
    conf.write_text('SBC_ENABLED="1"\nSBC_TLS="1"\nSBC_TLS_PORT="5071"\nSBC_TLS_CERT=a b\nSBC_EXT_IF=\'x\n')
    values = tls.sbc_conf(str(conf))
    assert values == {"SBC_ENABLED": "1", "SBC_TLS": "1", "SBC_TLS_PORT": "5071", "SBC_TLS_CERT": "", "SBC_EXT_IF": ""}
    assert tls.tls_wanted(values)
    local = tmp_path / "sbc-local.cfg"
    local.write_text('#!substdef "!SBC_EXT_IP!1.2.3.4!g"\n#!define SBC_TLS\n')
    assert tls.listener_on(str(local))
    local.write_text("#!define SBC_TLS_NAMECHECK\n")
    assert not tls.listener_on(str(local))
    assert os.path.basename(tls.TLS_DIR) == "tls"


def test_ca_directory_follows_the_bundle(pki, env) -> None:
    tls.setup(CONF, config(pki), module=str(env["module"]))
    ca = env["dir"] / "ca"
    assert len([p for p in ca.iterdir() if not p.name.startswith(".")]) == 2
    # A trust store change: the reload rebuilds the directory and reloads.
    env["bundle"].write_bytes(pki["ca.crt"])
    rpc = Rpc()
    assert run_reload(pki, env, rpc=rpc)[0] == "reloaded"
    assert len([p for p in ca.iterdir() if not p.name.startswith(".")]) == 1
    assert len(rpc.calls) == 1
    # Same bundle: nothing to do.
    assert run_reload(pki, env, rpc=rpc)[0] == "unchanged"


def test_split_pem_skips_junk() -> None:
    one = b"-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n"
    assert tls.split_pem(b"junk\n" + one + b"-----BEGIN CERTIFICATE-----\ncut off") == [one]
