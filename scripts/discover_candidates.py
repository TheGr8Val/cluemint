#!/usr/bin/env python3
"""ClueMint — suggest candidate tools for human review.

Deliberately conservative:
  * makes NO network request unless --online is passed, and then exactly ONE
    unauthenticated-by-default GitHub search request (capped at 30 results);
  * records only public repository metadata (URL, description, license, language,
    last push date, open-issue count) — no user profiles, no personal data;
  * never writes to data/tools/ and never assigns anything but 'needs-review'.
    A human must review each stub and add it deliberately.

Usage:
  python scripts/discover_candidates.py --input sample_search.json
  python scripts/discover_candidates.py --online --topic osint --limit 20 > candidates.yaml
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

from validate_catalogue import DATA_DIR, load_and_validate

SEARCH_URL = "https://api.github.com/search/repositories"
MAX_LIMIT = 30


def normalize_repo_url(url: str) -> str:
    url = url.strip().lower().rstrip("/")
    return url[:-4] if url.endswith(".git") else url


def known_repositories(data_dir: Path = DATA_DIR) -> set[str]:
    _, tools, _ = load_and_validate(data_dir)
    return {normalize_repo_url(t["repository"]) for t in tools}


def parse_candidates(payload: dict, known: set[str]) -> list[dict]:
    """Turn a GitHub search payload into ClueMint stub records (status: needs-review)."""
    stubs = []
    for item in payload.get("items", []):
        url = item.get("html_url")
        if not url or normalize_repo_url(url) in known or item.get("archived") or item.get("fork"):
            continue
        pushed = item.get("pushed_at")
        stubs.append({
            "name": item.get("name"),
            "repository": url,
            "homepage": item.get("homepage") or url,
            "description": (item.get("description") or "").strip() or "TODO: describe this tool.",
            "status": "needs-review",
            "tasks": [],  # TODO: a human assigns task IDs from data/taxonomies/tasks.yaml
            "language": item.get("language") or "unknown",
            "license": (item.get("license") or {}).get("spdx_id") or "unknown",
            "documentation": "unknown",
            "install": {"method": "source", "command": "TODO"},
            "requirements": {"api_key": False, "docker": False},
            "ai_integration": {"mcp": False, "api": False, "structured_output": False},
            "maintenance": {
                "last_commit": pushed[:10] if pushed else None,
                "last_release": None,
                "open_issues": item.get("open_issues_count"),
            },
        })
    return stubs


def fetch_search(topic: str, limit: int) -> dict:
    limit = max(1, min(limit, MAX_LIMIT))
    query = urllib.parse.urlencode({"q": f"topic:{topic}", "sort": "stars", "order": "desc", "per_page": limit})
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ClueMint-candidate-discovery"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{SEARCH_URL}?{query}", headers=headers)
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 (fixed https URL)
        return json.load(response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Suggest ClueMint candidate tools (needs-review stubs).")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="Read a saved GitHub search JSON file (offline).")
    source.add_argument("--online", action="store_true", help="Make ONE GitHub search request.")
    parser.add_argument("--topic", default="osint")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args(argv)

    if not args.input and not args.online:
        print("ClueMint: no source selected. Use --input FILE (offline) or --online (one request).", file=sys.stderr)
        return 2
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8")) if args.input else fetch_search(args.topic, args.limit)
    except (OSError, ValueError) as exc:
        print(f"ClueMint: could not load candidates: {exc}", file=sys.stderr)
        return 1
    stubs = parse_candidates(payload, known_repositories(args.data_dir))
    yaml.safe_dump(stubs, sys.stdout, sort_keys=False, allow_unicode=True)
    print(f"# {len(stubs)} candidate stub(s) — all 'needs-review'; nothing was added to the catalogue.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
