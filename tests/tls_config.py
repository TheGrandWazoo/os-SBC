#!/usr/bin/env python3
"""Add a certificate to a fixture config.xml, as System > Trust stores it (#105).

For the CI service test and local runs: the TLS fixture names the refid
"sbccert" but holds no certificate, so none is ever committed. This writes
a copy of the fixture with a <cert> (and, with --ca, the issuing <ca>)
whose PEM data is base64-encoded, as OPNsense keeps it in config.xml.

    tls_config.py --fixture tests/fixtures/config/tls.xml --out /conf/config.xml \
        --cert sbc.crt --key sbc.key [--ca ca.crt]
"""

from __future__ import annotations

import argparse
import base64
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def add(root: ET.Element, tag: str, refid: str, descr: str, crt: bytes, prv: bytes | None = None,
        caref: str | None = None) -> None:
    item = ET.SubElement(root, tag)
    ET.SubElement(item, "refid").text = refid
    ET.SubElement(item, "descr").text = descr
    if caref:
        ET.SubElement(item, "caref").text = caref
    ET.SubElement(item, "crt").text = base64.b64encode(crt).decode()
    if prv is not None:
        ET.SubElement(item, "prv").text = base64.b64encode(prv).decode()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fixture", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--cert", required=True, type=Path)
    ap.add_argument("--key", required=True, type=Path)
    ap.add_argument("--ca", type=Path)
    ap.add_argument("--refid", default="sbccert")
    args = ap.parse_args()
    tree = ET.parse(args.fixture)
    root = tree.getroot()
    if args.ca:
        add(root, "ca", "sbcca", "Test CA", args.ca.read_bytes())
    add(root, "cert", args.refid, "SBC test certificate", args.cert.read_bytes(), args.key.read_bytes(),
        "sbcca" if args.ca else None)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tree.write(args.out, encoding="utf-8", xml_declaration=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
