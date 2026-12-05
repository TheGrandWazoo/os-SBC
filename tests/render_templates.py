#!/usr/bin/env python3
"""Render os-sbc's configd templates with OPNsense's own template engine.

Test T-CFG-1 (TST-SBC-0001). Runs where opnsense/core is checked out (the CI
build VM): imports core's service modules, loads a fixture config.xml and
generates the OPNsense/SBC templates under --out, raising on any template
error instead of logging it to syslog as configd does.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--core", required=True, type=Path, help="opnsense/core checkout")
    ap.add_argument("--templates", required=True, type=Path, help="src/opnsense/service/templates")
    ap.add_argument("--config", required=True, type=Path, help="fixture config.xml")
    ap.add_argument("--out", required=True, type=Path, help="output root")
    args = ap.parse_args()

    # core's config.py still imports the pre-3.9 alias.
    sys.modules.setdefault("xml.etree.cElementTree", xml.etree.ElementTree)
    sys.path.insert(0, str(args.core / "src/opnsense/service"))
    from modules.config import Config
    from modules.template import Template

    template = Template(target_root_directory=str(args.out), template_dir=f"{args.templates}/")
    template.set_config(Config(str(args.config)).get())
    written = []
    for module in template.iter_modules("OPNsense/SBC"):
        written += template._generate(module)  # raises, unlike generate()
    if not written:
        print("no files generated", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
