#!/usr/bin/env python3
"""ClueMint — validate the task taxonomy and tool records (YAML source of truth)."""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

STATUSES = ("needs-review", "experimental", "recommended", "unmaintained", "do-not-automate")
DOC_LEVELS = ("good", "fair", "poor", "unknown")
INSTALL_METHODS = ("pip", "docker", "binary", "source", "web")

REQUIRED_FIELDS = (
    "name", "repository", "homepage", "description", "status", "tasks", "language",
    "license", "documentation", "install", "requirements", "ai_integration", "maintenance",
)
OPTIONAL_FIELDS = ("notes", "review", "safety")
REVIEW_FIELDS = ("reviewed_by", "reviewed_at", "notes")
SAFETY_FIELDS = ("authorized_use_only", "concerns")
SUB_FIELDS = {
    "install": ("method", "command"),
    "requirements": ("api_key", "docker"),
    "ai_integration": ("mcp", "api", "structured_output"),
    "maintenance": ("last_commit", "last_release", "open_issues"),
}
# Optional sub-fields: allowed but not required.
OPTIONAL_SUB_FIELDS = {"maintenance": ("stars",)}


def load_yaml(path: Path):
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        raise ValueError(f"{path.name}: invalid YAML: {exc}") from exc


def _is_http_url(value) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _is_nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_iso_date(value) -> bool:
    """True for a date/datetime object or a string Python parses as ISO 8601 (e.g. 2026-01-31)."""
    if isinstance(value, dt.date):
        return True
    if isinstance(value, str):
        try:
            dt.datetime.fromisoformat(value.strip())
            return True
        except ValueError:
            return False
    return False


def _is_date_or_none(value) -> bool:
    return value is None or _is_iso_date(value)


def validate_tasks(doc) -> tuple[list[dict], list[str]]:
    """Return (tasks, errors) for a parsed tasks.yaml document."""
    errors: list[str] = []
    if not isinstance(doc, dict) or not isinstance(doc.get("tasks"), list):
        return [], ["tasks.yaml: top-level 'tasks' list is required"]
    seen: set[str] = set()
    for i, task in enumerate(doc["tasks"]):
        where = f"tasks.yaml[{i}]"
        if not isinstance(task, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        for key in ("id", "name", "description"):
            if not _is_nonempty_str(task.get(key)):
                errors.append(f"{where}: '{key}' must be a non-empty string")
        tid = task.get("id")
        if isinstance(tid, str):
            if tid in seen:
                errors.append(f"{where}: duplicate task id '{tid}'")
            seen.add(tid)
    return doc["tasks"], errors


def validate_tool(record, task_ids: set[str], filename: str) -> list[str]:
    """Return a list of human-readable errors for one tool record."""
    if not isinstance(record, dict):
        return [f"{filename}: record must be a mapping"]
    errors: list[str] = []

    def err(msg: str) -> None:
        errors.append(f"{filename}: {msg}")

    for key in record:
        if key not in REQUIRED_FIELDS and key not in OPTIONAL_FIELDS:
            err(f"unknown field '{key}'")
    for key in REQUIRED_FIELDS:
        if key not in record:
            err(f"missing required field '{key}'")

    for key in ("name", "description", "language", "license"):
        if key in record and not _is_nonempty_str(record[key]):
            err(f"'{key}' must be a non-empty string")
    for key in ("repository", "homepage"):
        if key in record and not _is_http_url(record[key]):
            err(f"'{key}' must be an http(s) URL")

    if "status" in record and record["status"] not in STATUSES:
        err(f"'status' must be one of {', '.join(STATUSES)}")
    if "documentation" in record and record["documentation"] not in DOC_LEVELS:
        err(f"'documentation' must be one of {', '.join(DOC_LEVELS)}")

    tasks = record.get("tasks")
    if "tasks" in record:
        if not isinstance(tasks, list) or not tasks:
            err("'tasks' must be a non-empty list of task IDs")
        else:
            for t in tasks:
                if t not in task_ids:
                    err(f"unknown task id '{t}' (not in data/taxonomies/tasks.yaml)")

    for section, keys in SUB_FIELDS.items():
        block = record.get(section)
        if section not in record:
            continue
        if not isinstance(block, dict):
            err(f"'{section}' must be a mapping")
            continue
        for key in keys:
            if key not in block:
                err(f"'{section}.{key}' is required")
        allowed = keys + OPTIONAL_SUB_FIELDS.get(section, ())
        for key in block:
            if key not in allowed:
                err(f"unknown field '{section}.{key}'")

    install = record.get("install")
    if isinstance(install, dict):
        if "method" in install and install["method"] not in INSTALL_METHODS:
            err(f"'install.method' must be one of {', '.join(INSTALL_METHODS)}")
        if "command" in install and not _is_nonempty_str(install["command"]):
            err("'install.command' must be a non-empty string")

    for section in ("requirements", "ai_integration"):
        block = record.get(section)
        if isinstance(block, dict):
            for key in SUB_FIELDS[section]:
                if key in block and not isinstance(block[key], bool):
                    err(f"'{section}.{key}' must be true or false")

    maint = record.get("maintenance")
    if isinstance(maint, dict):
        for key in ("last_commit", "last_release"):
            if key in maint and not _is_date_or_none(maint[key]):
                err(f"'maintenance.{key}' must be an ISO date (YYYY-MM-DD) or null")
        for key in ("open_issues", "stars"):
            count = maint.get(key)
            if count is not None and (isinstance(count, bool) or not isinstance(count, int) or count < 0):
                err(f"'maintenance.{key}' must be a non-negative integer or null")

    # Optional human-review and safety blocks: shape checks apply to every status.
    if "review" in record:
        review = record["review"]
        if not isinstance(review, dict):
            err("'review' must be a mapping")
        else:
            for key in review:
                if key not in REVIEW_FIELDS:
                    err(f"unknown field 'review.{key}'")
            if "reviewed_by" in review and not _is_nonempty_str(review["reviewed_by"]):
                err("'review.reviewed_by' must be a non-empty string")
            if "reviewed_at" in review and not _is_iso_date(review["reviewed_at"]):
                err("'review.reviewed_at' must be a valid ISO 8601 date (YYYY-MM-DD)")
    if "safety" in record:
        safety = record["safety"]
        if not isinstance(safety, dict):
            err("'safety' must be a mapping")
        else:
            for key in safety:
                if key not in SAFETY_FIELDS:
                    err(f"unknown field 'safety.{key}'")
            if not isinstance(safety.get("authorized_use_only"), bool):
                err("'safety.authorized_use_only' is required and must be true or false")
            concerns = safety.get("concerns", [])
            if not isinstance(concerns, list) or not all(_is_nonempty_str(c) for c in concerns):
                err("'safety.concerns' must be a list of non-empty strings")

    # Human sign-off: "recommended" is never automatic.
    if record.get("status") == "recommended":
        review = record.get("review") if isinstance(record.get("review"), dict) else {}
        safety = record.get("safety") if isinstance(record.get("safety"), dict) else {}
        problems = []
        if not _is_nonempty_str(review.get("reviewed_by")):
            problems.append("review.reviewed_by must be non-empty")
        if not _is_iso_date(review.get("reviewed_at")):
            problems.append("review.reviewed_at must be a valid ISO 8601 date")
        if safety.get("authorized_use_only") is not True:
            problems.append("safety.authorized_use_only must be true")
        if record.get("documentation") not in ("good", "fair"):
            problems.append("documentation must be good or fair")
        license_value = record.get("license")
        if not _is_nonempty_str(license_value) or license_value.strip().lower() == "unknown":
            problems.append("license must be present (not empty or 'unknown')")
        for problem in problems:
            err(f"cannot be 'recommended': {problem}")

    return errors


def load_and_validate(data_dir: Path = DATA_DIR) -> tuple[list[dict], list[dict], list[str]]:
    """Load tasks and tools; return (tasks, tools, errors). Each tool gets an 'id' from its filename."""
    errors: list[str] = []
    tasks_path = data_dir / "taxonomies" / "tasks.yaml"
    tasks: list[dict] = []
    try:
        tasks, task_errors = validate_tasks(load_yaml(tasks_path))
        errors.extend(task_errors)
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    task_ids = {t["id"] for t in tasks if isinstance(t, dict) and isinstance(t.get("id"), str)}

    tools: list[dict] = []
    seen_names: dict[str, str] = {}
    for path in sorted((data_dir / "tools").glob("*.yaml")):
        try:
            record = load_yaml(path)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        rec_errors = validate_tool(record, task_ids, path.name)
        errors.extend(rec_errors)
        if isinstance(record, dict):
            key = str(record.get("name", "")).strip().lower()
            if key and key in seen_names:
                errors.append(f"{path.name}: duplicate tool name '{record['name']}' (also in {seen_names[key]})")
            seen_names.setdefault(key, path.name)
            if not rec_errors:
                tools.append({"id": path.stem, **record})
    return tasks, tools, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate ClueMint YAML records.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args(argv)
    _, tools, errors = load_and_validate(args.data_dir)
    if errors:
        print("ClueMint validation FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"ClueMint validation OK: {len(tools)} tool record(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
