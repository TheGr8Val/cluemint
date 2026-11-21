#!/usr/bin/env python3
"""ClueMint — build the static JSON catalogue from YAML records."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

from validate_catalogue import DATA_DIR, ROOT, load_and_validate

PROJECT = "ClueMint"
TITLE = "ClueMint — OSINT Tool Discovery"
TAGLINE = "Fresh clues. Curated tools. Clear judgment."
DESCRIPTION = (
    "ClueMint is a continuously refreshed, human-curated catalogue that helps investigators "
    "find, evaluate, and responsibly use open-source OSINT tools, investigation workflows, "
    "and AI-ready integrations."
)
NOTICE = (
    "Statuses are assigned by human reviewers. 'needs-review' means no judgment has been made. "
    "Nothing in this catalogue is automatically recommended or certified safe."
)
SCHEMA_VERSION = 1
DEFAULT_OUTPUT = ROOT / "site" / "catalogue.json"


class CatalogueError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)[:10]


def normalize_tool(tool: dict) -> dict:
    maint = tool["maintenance"]
    out = {
        "id": tool["id"],
        "name": tool["name"].strip(),
        "repository": tool["repository"],
        "homepage": tool["homepage"],
        "description": " ".join(tool["description"].split()),
        "status": tool["status"],
        "tasks": list(tool["tasks"]),
        "language": tool["language"],
        "license": tool["license"],
        "documentation": tool["documentation"],
        "install": dict(tool["install"]),
        "requirements": dict(tool["requirements"]),
        "ai_integration": dict(tool["ai_integration"]),
        "maintenance": {
            "last_commit": _iso(maint["last_commit"]),
            "last_release": _iso(maint["last_release"]),
            "open_issues": maint["open_issues"],
        },
    }
    if "stars" in maint:
        out["maintenance"]["stars"] = maint["stars"]
    if tool.get("notes"):
        out["notes"] = " ".join(str(tool["notes"]).split())
    if isinstance(tool.get("review"), dict):
        review = tool["review"]
        out["review"] = {k: _iso(v) if k == "reviewed_at" else v for k, v in review.items()}
    if isinstance(tool.get("safety"), dict):
        out["safety"] = dict(tool["safety"])
    return out


def build_catalogue(data_dir: Path = DATA_DIR, now: dt.datetime | None = None) -> dict:
    tasks, tools, errors = load_and_validate(data_dir)
    if errors:
        raise CatalogueError(errors)
    if now is None:
        epoch = os.environ.get("SOURCE_DATE_EPOCH")
        now = dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc) if epoch else dt.datetime.now(dt.timezone.utc)

    normalized = sorted((normalize_tool(t) for t in tools), key=lambda t: t["name"].lower())
    task_out = [
        {
            "id": t["id"],
            "name": t["name"],
            "description": " ".join(t["description"].split()),
            "tool_count": sum(1 for tool in normalized if t["id"] in tool["tasks"]),
        }
        for t in tasks
    ]
    return {
        "meta": {
            "project": PROJECT,
            "title": TITLE,
            "tagline": TAGLINE,
            "description": DESCRIPTION,
            "notice": NOTICE,
            "schema_version": SCHEMA_VERSION,
            "generator": "cluemint/scripts/build_catalogue.py",
            "generated_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "tool_count": len(normalized),
        },
        "tasks": task_out,
        "tools": normalized,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the ClueMint JSON catalogue.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    try:
        catalogue = build_catalogue(args.data_dir)
    except CatalogueError as exc:
        print("ClueMint build FAILED (validation errors):", file=sys.stderr)
        for e in exc.errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(catalogue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"ClueMint: wrote {catalogue['meta']['tool_count']} tool(s) to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
