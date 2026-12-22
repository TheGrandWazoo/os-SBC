#!/usr/bin/env python3
"""Check rendered destination-policy files (T-FRAUD-2, DES-SBC-0004 section 3).

Kamailio never reports a bad policy line: `kamailio -c` doesn't load the
tables, and mtree.reload answers Ok while skipping the line (RES-SBC-0007
F-3, F-6). So every file the templates render is parsed here instead:

    check_policy.py DIR [--trunks N]

DIR is a rendered sbc-policy directory (version, plan, trunks). Each table
must start with the header mtree accepts, ids must run 1, 2, 3..., prefixes
must be digits with an optional "+" (behind a three-digit trunk number in
"trunks"), values must be known words, and no prefix may appear twice.
--trunks N also checks that no trunk number is above N. Exit 0 when every
file is valid; otherwise each problem is printed and the exit code is 1.
Standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HEADER = "id(int,auto) tprefix(string) tvalue(string)"
VERSION_HEADER = "table_name(str) table_version(int)"
PLAN_VALUES = {"domestic", "toll-free", "international", "premium"}
TRUNK_VALUES = {"allow", "deny"}
PLAN_PREFIX = re.compile(r"\+[0-9]{1,15}")
TRUNK_PREFIX = re.compile(r"([0-9]{3})(\+?[0-9]{1,15})")


def check_table(path: Path, prefix: re.Pattern, values: set[str], max_trunk: int | None = None) -> list[str]:
    problems: list[str] = []
    try:
        lines = path.read_text(encoding="ascii").split("\n")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path.name}: unreadable: {exc}"]
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != HEADER:
        return [f"{path.name}: the first line must be '{HEADER}'"]
    seen: set[str] = set()
    for number, line in enumerate(lines[1:], start=1):
        parts = line.split(":")
        where = f"{path.name} line {number + 1}"
        if len(parts) != 3:
            problems.append(f"{where}: not id:prefix:value: {line!r}")
            continue
        row_id, key, value = parts
        if row_id != str(number):
            problems.append(f"{where}: id {row_id!r}, expected {number}")
        match = prefix.fullmatch(key)
        if not match:
            problems.append(f"{where}: bad prefix {key!r}")
        elif max_trunk is not None and not 1 <= int(match.group(1)) <= max_trunk:
            problems.append(f"{where}: trunk {match.group(1)} does not exist")
        if value not in values:
            problems.append(f"{where}: bad value {value!r}")
        if key in seen:
            problems.append(f"{where}: {key} is listed twice")
        seen.add(key)
    return problems


def check_version(path: Path) -> list[str]:
    try:
        lines = path.read_text(encoding="ascii").split("\n")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path.name}: unreadable: {exc}"]
    expected = [VERSION_HEADER, "plan:1", "trunks:1"]
    if [line for line in lines if line] != expected:
        return [f"{path.name}: expected exactly {expected}"]
    return []


def check_dir(directory: Path, trunks: int | None = None) -> list[str]:
    return (check_version(directory / "version")
            + check_table(directory / "plan", PLAN_PREFIX, PLAN_VALUES)
            + check_table(directory / "trunks", TRUNK_PREFIX, TRUNK_VALUES, trunks))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dir", type=Path)
    ap.add_argument("--trunks", type=int, help="number of trunks in kamailio.cfg")
    args = ap.parse_args(argv)
    problems = check_dir(args.dir, args.trunks)
    for problem in problems:
        print(problem)
    if not problems:
        print(f"{args.dir}: policy files valid")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
