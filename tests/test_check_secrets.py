"""Tests for scripts/check_secrets.py. Fake secrets are assembled at runtime so this file stays clean."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_secrets as cs  # noqa: E402

FAKE_GH_TOKEN = "ghp_" + "a1B2c3D4" * 5            # 40 chars after the prefix
FAKE_AWS_KEY = "AKIA" + "ABCDEFGH12345678"
FAKE_PEM = "-----BEGIN " + "RSA PRIVATE KEY-----"


@pytest.mark.parametrize(
    "line, label",
    [
        (f"token: {FAKE_GH_TOKEN}", "GitHub token"),
        (f"key = {FAKE_AWS_KEY}", "AWS access key ID"),
        (FAKE_PEM, "Private key block"),
        ('api_key = "' + "x9" * 12 + '"', "Hard-coded credential"),
    ],
)
def test_detects_secret_like_patterns(line, label):
    assert [lbl for _, lbl in cs.scan_text(line)] == [label]


def test_clean_text_and_placeholders_pass():
    text = "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}\nexport GITHUB_TOKEN=<your token>\nstatus: needs-review\n"
    assert cs.scan_text(text) == []


def test_allow_marker_skips_deliberate_fixture():
    assert cs.scan_text(f"x = '{FAKE_GH_TOKEN}'  # {cs.ALLOW_MARKER}") == []


def test_scan_files_reports_location_but_never_the_value(tmp_path):
    (tmp_path / "ok.txt").write_text("hello\n", encoding="utf-8")
    (tmp_path / "bad.txt").write_text(f"line1\nsecret: {FAKE_GH_TOKEN}\n", encoding="utf-8")
    (tmp_path / "blob.bin").write_bytes(b"\xff\xfe\x00" + FAKE_GH_TOKEN.encode())  # binary: skipped
    findings = cs.scan_files(tmp_path, ["ok.txt", "bad.txt", "blob.bin"])
    assert findings == [("bad.txt", 2, "GitHub token")]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_main_exit_codes_and_redaction(tmp_path, capsys):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("nothing here\n", encoding="utf-8")
    assert cs.main(["--root", str(tmp_path), "--include-untracked"]) == 0
    (tmp_path / "b.txt").write_text(f"{FAKE_GH_TOKEN}\n", encoding="utf-8")
    assert cs.main(["--root", str(tmp_path), "--include-untracked"]) == 1
    captured = capsys.readouterr()
    assert "b.txt:1: GitHub token" in captured.err
    assert FAKE_GH_TOKEN not in captured.out + captured.err
    # Without --include-untracked only committed/staged files count, so untracked b.txt is not scanned.
    assert cs.main(["--root", str(tmp_path)]) == 0
