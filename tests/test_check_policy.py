"""Tests for tests/check_policy.py, the T-FRAUD-2 check of rendered policy files."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("check_policy", Path(__file__).resolve().parent / "check_policy.py")
check_policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_policy)

HEADER = "id(int,auto) tprefix(string) tvalue(string)\n"
VERSION = "table_name(str) table_version(int)\nplan:1\ntrunks:1\n"


def write(tmp_path: Path, plan: str = "1:+1:domestic\n2:+1876:international\n",
          trunks: str = "1:001+53:deny\n2:001+44:allow\n", version: str = VERSION) -> Path:
    (tmp_path / "version").write_text(version)
    (tmp_path / "plan").write_text(HEADER + plan)
    (tmp_path / "trunks").write_text(HEADER + trunks)
    return tmp_path


def test_valid_files(tmp_path):
    assert check_policy.check_dir(write(tmp_path), trunks=1) == []


def test_empty_tables_are_valid(tmp_path):
    # The "Other" plan and trunks without prefix lists render a header only.
    assert check_policy.check_dir(write(tmp_path, plan="", trunks="")) == []


@pytest.mark.parametrize("trunks,problem", [
    ("1:001+53:PWNED\n", "bad value"),
    ("1:001+53;x:deny\n", "bad prefix"),
    ("1:+53:deny\n", "bad prefix"),          # no trunk number
    ("1:001+53:deny\n3:001+44:allow\n", "id '3', expected 2"),
    ("1:001+53:deny\n2:001+53:allow\n", "listed twice"),
    ("1:001+53:deny:x\n", "not id:prefix:value"),
    ("1:002+53:deny\n", "trunk 002 does not exist"),
    ("1:0011234567890123456:deny\n", "bad prefix"),  # 16 digits
])
def test_bad_trunk_rows(tmp_path, trunks, problem):
    problems = check_policy.check_dir(write(tmp_path, trunks=trunks), trunks=1)
    assert any(problem in p for p in problems), problems


def test_bad_header_and_version(tmp_path):
    write(tmp_path)
    (tmp_path / "plan").write_text("\n" + HEADER)  # a blank first line, as a template slip would give
    (tmp_path / "version").write_text("table_name(str) table_version(int)\npol:1\n")
    problems = check_policy.check_dir(tmp_path)
    assert any("plan: the first line" in p for p in problems)
    assert any("version" in p for p in problems)


def test_str_columns_are_refused(tmp_path):
    # mtree refuses "str" columns (RES-SBC-0007 F-1).
    write(tmp_path)
    (tmp_path / "trunks").write_text("id(int,auto) tprefix(str) tvalue(str)\n")
    assert check_policy.check_dir(tmp_path)


def test_missing_file(tmp_path):
    write(tmp_path)
    (tmp_path / "trunks").unlink()
    assert check_policy.main([str(tmp_path)]) == 1
