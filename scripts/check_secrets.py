#!/usr/bin/env python3
"""ClueMint — fail if a secret-like pattern appears in tracked files.

A lightweight guard, not a replacement for a full secret scanner. Matched values are never
printed: output shows only file, line number, and the kind of pattern.

    python scripts/check_secrets.py                      # scan files tracked by git (used in CI)
    python scripts/check_secrets.py --include-untracked  # also scan new files not yet committed

A line containing `cluemint:allow-secret` is ignored (for deliberate test fixtures only).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOW_MARKER = "cluemint:allow-secret"
MAX_BYTES = 1_000_000

PATTERNS = {
    "GitHub token": r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b",
    "GitHub fine-grained token": r"\bgithub_pat_[A-Za-z0-9_]{22,}\b",
    "AWS access key ID": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "Anthropic API key": r"\bsk-ant-[A-Za-z0-9_-]{20,}",
    "OpenAI-style API key": r"\bsk-[A-Za-z0-9]{32,}\b",
    "Slack token": r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
    "Google API key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "Private key block": r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY",
    "Hard-coded credential": (
        r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b['\"]?\s*[:=]\s*['\"][A-Za-z0-9/+=_\-]{16,}['\"]"
    ),
}
_COMPILED = {label: re.compile(pattern) for label, pattern in PATTERNS.items()}


def scan_text(text: str) -> list[tuple[int, str]]:
    """Return (line_number, pattern_label) for each suspicious line. Values are not returned."""
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        for label, regex in _COMPILED.items():
            if regex.search(line):
                findings.append((number, label))
    return findings


def scan_files(root: Path, relative_paths) -> list[tuple[str, int, str]]:
    findings = []
    for rel in sorted(set(relative_paths)):
        path = root / rel
        try:
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                continue
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # unreadable or binary: skip
        findings.extend((rel, number, label) for number, label in scan_text(text))
    return findings


def list_files(root: Path, include_untracked: bool) -> list[str]:
    command = ["git", "ls-files", "-z"]
    if include_untracked:
        command += ["--cached", "--others", "--exclude-standard"]
    output = subprocess.run(command, cwd=root, capture_output=True, check=True).stdout
    return [p for p in output.decode("utf-8", "replace").split("\0") if p]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail if secret-like patterns are found in tracked files.")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--include-untracked", action="store_true", help="Also scan untracked, non-ignored files.")
    args = parser.parse_args(argv)
    try:
        files = list_files(args.root, args.include_untracked)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"ClueMint secret scan could not list files via git: {exc}", file=sys.stderr)
        return 2
    findings = scan_files(args.root, files)
    if findings:
        print("ClueMint secret scan FAILED: secret-like patterns found (values hidden):", file=sys.stderr)
        for rel, number, label in findings:
            print(f"  - {rel}:{number}: {label}", file=sys.stderr)
        print("Remove the secret, rotate it if it was real, or mark a deliberate fixture with "
              f"'{ALLOW_MARKER}'.", file=sys.stderr)
        return 1
    print(f"ClueMint secret scan OK: {len(files)} file(s) checked, no secret-like patterns.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
