#!/usr/bin/env python3
"""ClueMint — refresh objective GitHub maintenance metadata in tool YAML records.

Opt-in maintenance utility: it makes network requests only when you run it, and it never
publishes anything. It updates ONLY these fields (nothing else is ever touched):

    maintenance.last_commit   <- repo pushed_at (or updated_at)
    maintenance.last_release  <- latest release published_at
    maintenance.open_issues   <- open_issues_count (GitHub counts open PRs here too)
    maintenance.stars         <- stargazers_count
    license                   <- only if currently null/"unknown"
    language                  <- only if currently null/"unknown"

It never changes status, tasks, review, description, install, ai_integration, or notes, and
never sets "recommended". Edits are made in place so comments and formatting are preserved.

Usage:
    python scripts/refresh_maintenance.py --dry-run --limit 2
    python scripts/refresh_maintenance.py --repo soxoj/maigret
    python scripts/refresh_maintenance.py --force

The token is read from the GITHUB_TOKEN environment variable into memory only, used solely
for the Authorization header, and is never logged, printed, cached, or written to disk.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml

from validate_catalogue import DATA_DIR, load_yaml, validate_tasks, validate_tool

API_ROOT = "https://api.github.com"
TOKEN_ENV = "GITHUB_TOKEN"
TIMEOUT_SECONDS = 30
SAFETY_MARGIN = 10      # stop when X-RateLimit-Remaining is at or below this
MAX_RETRIES = 3         # retries per URL (so at most 4 attempts)
RATE_LIMIT_WAIT = 60    # seconds, for 403/429 without Retry-After or an exhausted quota
RESET_BUFFER = 1        # seconds added when waiting for X-RateLimit-Reset
BACKOFF_BASE = 2        # network/5xx errors wait 1s, 2s, 4s

# The only (section, key) pairs this script may ever write. section None = top level.
ALLOWED_FIELDS = {
    ("maintenance", "last_commit"),
    ("maintenance", "last_release"),
    ("maintenance", "open_issues"),
    ("maintenance", "stars"),
    (None, "license"),
    (None, "language"),
}
DATE_KEYS = {"last_commit", "last_release"}


class RateLimitStop(Exception):
    """Stop the whole run safely (quota nearly exhausted)."""


class FatalAPIError(Exception):
    """Stop the whole run (e.g. the token was rejected)."""


class RequestFailed(Exception):
    """This record failed; continue with the next one."""


class PatchError(Exception):
    """The YAML could not be safely edited in place; the file is left untouched."""


# --------------------------------------------------------------------------- HTTP

@dataclass
class Response:
    status: int            # 200, 304 or 404
    data: object = None
    etag: str | None = None


def _urllib_transport(url: str, headers: dict, timeout: float):
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https host)
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


class GitHubClient:
    """Serial GitHub REST client with polite rate-limit handling. No threads, no concurrency."""

    def __init__(self, token=None, transport=None, sleep=time.sleep, clock=time.time, log=None):
        self._token = token or None
        self._transport = transport or _urllib_transport
        self._sleep = sleep
        self._clock = clock
        self._log = log or (lambda message: print(message, file=sys.stderr))
        self.requests_used = 0
        self.remaining: int | None = None

    @property
    def authenticated(self) -> bool:
        return self._token is not None

    def _rate_limit_wait(self, headers: dict, body: bytes, status: int):
        """Return (seconds, reason, quota_refreshes) for a rate-limit style response, or None."""
        retry_after = headers.get("retry-after")
        if retry_after is not None:
            try:
                return float(retry_after), f"Retry-After {retry_after}s", False
            except ValueError:
                pass
        if headers.get("x-ratelimit-remaining") == "0":
            try:
                seconds = max(0.0, float(headers["x-ratelimit-reset"]) - self._clock()) + RESET_BUFFER
                return seconds, "quota exhausted; waiting for X-RateLimit-Reset", True
            except (KeyError, ValueError):
                return RATE_LIMIT_WAIT, "quota exhausted; no valid reset time", True
        if status == 429 or b"rate limit" in body.lower():
            return RATE_LIMIT_WAIT, f"rate limited (HTTP {status})", False
        return None

    def get(self, path: str, etag: str | None = None) -> Response:
        url = API_ROOT + path
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "ClueMint-maintenance-refresh",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if etag:
            headers["If-None-Match"] = etag

        retries = 0
        while True:
            if self.remaining is not None and self.remaining <= SAFETY_MARGIN:
                raise RateLimitStop(
                    f"stopped safely: only {self.remaining} API requests remain (safety margin {SAFETY_MARGIN})"
                )
            self.requests_used += 1
            refresh_quota = False
            try:
                status, raw_headers, body = self._transport(url, headers, TIMEOUT_SECONDS)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = f"network error ({type(exc).__name__})"
                wait, reason = BACKOFF_BASE ** retries, "network error backoff"
            else:
                resp_headers = {k.lower(): v for k, v in raw_headers.items()}
                remaining = resp_headers.get("x-ratelimit-remaining", "")
                if remaining.isdigit():
                    self.remaining = int(remaining)
                if status == 200:
                    try:
                        return Response(200, json.loads(body), resp_headers.get("etag"))
                    except ValueError as exc:
                        raise RequestFailed("GitHub returned invalid JSON") from exc
                if status == 304:
                    return Response(304, None, etag)
                if status == 404:
                    return Response(404)
                if status == 401:
                    raise FatalAPIError("GitHub rejected the credentials (HTTP 401)")
                limited = self._rate_limit_wait(resp_headers, body, status) if status in (403, 429) else None
                if limited:
                    wait, reason, refresh_quota = limited
                    last_error = f"rate limited (HTTP {status})"
                elif status >= 500:
                    last_error = f"GitHub server error (HTTP {status})"
                    wait, reason = BACKOFF_BASE ** retries, "server error backoff"
                else:
                    raise RequestFailed(f"HTTP {status}")

            if retries >= MAX_RETRIES:
                raise RequestFailed(f"{last_error}; gave up after {MAX_RETRIES} retries")
            retries += 1
            self._log(f"  waiting {wait:g}s before retry {retries}/{MAX_RETRIES} ({reason})")
            self._sleep(wait)
            if refresh_quota:
                self.remaining = None  # quota reset; the next response will tell us the new value


class EtagCache:
    """Maps API path -> ETag in data/cache/github_etags.json. Never stores tokens or response bodies."""

    def __init__(self, path: Path):
        self.path = path
        self.entries: dict[str, str] = {}
        self.dirty = False
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.entries = {k: v for k, v in loaded.items() if isinstance(k, str) and isinstance(v, str)}
        except (OSError, ValueError):
            pass

    def get(self, key: str) -> str | None:
        return self.entries.get(key)

    def update(self, new: dict[str, str]) -> None:
        for key, value in new.items():
            if self.entries.get(key) != value:
                self.entries[key] = value
                self.dirty = True

    def save(self) -> None:
        if self.dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            _write_atomic(self.path, (json.dumps(self.entries, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            self.dirty = False


def _write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# --------------------------------------------------------------------------- planning

_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


def parse_repo(url) -> tuple[str, str] | None:
    """Return (owner, repo) for a github.com repository URL, else None."""
    if not isinstance(url, str):
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) != 2:
        return None
    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not _NAME.match(owner) or not _NAME.match(repo) or {owner, repo} & {".", ".."}:
        return None
    return owner, repo


def _norm(value):
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_norm(v) for v in value]
    return value


def _iso_date(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _is_unset(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in ("", "unknown"))


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def plan_changes(record: dict, repo: dict | None, release: dict | None):
    """Return ({(section, key): new_value}, notes). Only ALLOWED_FIELDS can appear."""
    changes: dict[tuple, object] = {}
    notes: list[str] = []
    maint = record.get("maintenance") if isinstance(record.get("maintenance"), dict) else {}

    def propose(section, key, new, current):
        if new is not None and _norm(current) != new:
            changes[(section, key)] = new

    if repo is not None:
        propose("maintenance", "last_commit", _iso_date(repo.get("pushed_at") or repo.get("updated_at")), maint.get("last_commit"))
        propose("maintenance", "open_issues", _count(repo.get("open_issues_count")), maint.get("open_issues"))
        propose("maintenance", "stars", _count(repo.get("stargazers_count")), maint.get("stars"))
        if _is_unset(record.get("license")):
            lic = repo.get("license")
            spdx = lic.get("spdx_id") if isinstance(lic, dict) else None
            if spdx and spdx != "NOASSERTION":
                propose(None, "license", spdx, record.get("license"))
        if _is_unset(record.get("language")) and isinstance(repo.get("language"), str):
            propose(None, "language", repo["language"], record.get("language"))
        if repo.get("archived"):
            notes.append("repository is archived on GitHub; consider a human review of its status (not changed automatically)")
    if release is not None:
        published = _iso_date(release.get("published_at"))
        if published is None and release.get("tag_name"):
            notes.append("latest release has no published_at date; last_release left unchanged (schema requires an ISO date)")
        propose("maintenance", "last_release", published, maint.get("last_release"))
    return changes, notes


# --------------------------------------------------------------------------- in-place YAML patching

def _format_value(key: str, value) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if key in DATE_KEYS:
        return str(value)  # bare ISO date, which YAML reads as a date
    dumped = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True, width=10**6).rstrip()
    return dumped[:-3].rstrip() if dumped.endswith("...") else dumped


def _patch_top_level(text: str, key: str, value) -> str:
    pattern = re.compile(
        rf"^(?P<head>{re.escape(key)}:[ \t]*)(?P<val>[^#\r\n]*?)(?P<tail>[ \t]+#[^\r\n]*)?[ \t]*(?=\r?$)", re.M
    )
    match = pattern.search(text)
    if not match:
        raise PatchError(f"could not find a top-level '{key}:' line to edit")
    new = match.group("head") + _format_value(key, value) + (match.group("tail") or "")
    return text[: match.start()] + new + text[match.end():]


def _patch_maintenance(text: str, values: dict[str, object]) -> str:
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if re.match(r"^maintenance:[ \t]*(#.*)?\r?\n?$", line)), None)
    if start is None:
        raise PatchError("'maintenance:' must be a block mapping to be edited in place")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line.strip() and not line[0].isspace() and not line.startswith("#"):
            end = i
            break
    for key, value in values.items():
        pattern = re.compile(
            rf"^(?P<head>[ \t]+{re.escape(key)}:[ \t]*)(?P<val>[^#\r\n]*?)(?P<tail>[ \t]+#[^\r\n]*)?[ \t]*(?P<eol>\r?\n?)$"
        )
        formatted = _format_value(key, value)
        for i in range(start + 1, end):
            match = pattern.match(lines[i])
            if match:
                lines[i] = match.group("head") + formatted + (match.group("tail") or "") + match.group("eol")
                break
        else:
            content = [i for i in range(start + 1, end) if lines[i].strip() and not lines[i].lstrip().startswith("#")]
            if not content:
                raise PatchError("'maintenance:' block is empty; cannot insert fields")
            last = content[-1]
            indent = re.match(r"[ \t]*", lines[last]).group(0)
            if not lines[last].endswith("\n"):
                lines[last] += newline
            lines.insert(last + 1, f"{indent}{key}: {formatted}{newline}")
            end += 1
    return "".join(lines)


def apply_changes(text: str, changes: dict[tuple, object]) -> str:
    for field_id in changes:
        if field_id not in ALLOWED_FIELDS:
            raise PatchError(f"refusing to edit protected field {field_id}")
    for (section, key), value in changes.items():
        if section is None:
            text = _patch_top_level(text, key, value)
    maint = {key: value for (section, key), value in changes.items() if section == "maintenance"}
    return _patch_maintenance(text, maint) if maint else text


def build_patched_text(text: str, record: dict, changes: dict, task_ids: set[str], filename: str) -> str:
    """Patch in place, then prove the result parses to exactly the original data plus the changes."""
    new_text = apply_changes(text, changes)
    try:
        reparsed = yaml.safe_load(new_text)
    except yaml.YAMLError as exc:
        raise PatchError(f"edited YAML would not parse: {exc}") from exc
    expected = copy.deepcopy(record)
    for (section, key), value in changes.items():
        (expected if section is None else expected[section])[key] = value
    if _norm(reparsed) != _norm(expected):
        raise PatchError("round-trip check failed (unexpected YAML formatting); file left untouched")
    errors = validate_tool(reparsed, task_ids, filename)
    if errors:
        raise PatchError("result would fail validation: " + "; ".join(errors))
    return new_text


# --------------------------------------------------------------------------- orchestration

@dataclass
class Result:
    name: str
    status: str  # updated | unchanged | failed | skipped
    detail: str = ""
    changes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class RunReport:
    results: list[Result] = field(default_factory=list)
    stopped: str | None = None

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)


def _show(value) -> str:
    return "null" if value is None else str(value)


def _describe_changes(record: dict, changes: dict) -> list[str]:
    lines = []
    for (section, key), new in changes.items():
        current = record.get(key) if section is None else (record.get(section) or {}).get(key)
        label = key if section is None else f"{section}.{key}"
        lines.append(f"{label}: {_show(_norm(current))} -> {_show(new)}")
    return lines


def format_result(result: Result, dry_run: bool) -> str:
    label = "would update" if dry_run and result.status == "updated" else result.status
    head = f"[{label}] {result.name}" + (f": {result.detail}" if result.detail else "")
    return "\n".join([head] + [f"    {c}" for c in result.changes] + [f"    note: {n}" for n in result.notes])


def format_summary(report: RunReport, client: GitHubClient, dry_run: bool) -> str:
    updated = "updated (planned, nothing written)" if dry_run else "updated"
    remaining = "unknown" if client.remaining is None else str(client.remaining)
    lines = [
        "",
        "ClueMint maintenance refresh summary" + (" [DRY RUN: no files written]" if dry_run else ""),
        f"  {updated}: {report.count('updated')}",
        f"  unchanged: {report.count('unchanged')}",
        f"  failed: {report.count('failed')}",
        f"  skipped: {report.count('skipped')}",
        f"  API requests used: {client.requests_used}",
        f"  remaining quota: {remaining}",
    ]
    if report.stopped:
        lines.append(f"  run stopped early: {report.stopped}")
    return "\n".join(lines)


def _refresh_one(path: Path, text: str, record: dict, owner: str, repo: str, client: GitHubClient,
                 cache: EtagCache, task_ids: set[str], dry_run: bool, force: bool) -> Result:
    repo_path = f"/repos/{owner}/{repo}"
    release_path = f"{repo_path}/releases/latest"
    name = f"{path.stem} ({owner}/{repo})"

    repo_resp = client.get(repo_path, None if force else cache.get(repo_path))
    if repo_resp.status == 404:
        raise RequestFailed("repository not found (HTTP 404)")
    release_resp = client.get(release_path, None if force else cache.get(release_path))

    pending = {p: r.etag for p, r in ((repo_path, repo_resp), (release_path, release_resp)) if r.status == 200 and r.etag}
    if repo_resp.status == 304 and release_resp.status in (304, 404):
        if release_resp.status == 304 or not cache.get(release_path):
            return Result(name, "unchanged", "not modified (HTTP 304)")

    changes, notes = plan_changes(
        record,
        repo_resp.data if repo_resp.status == 200 else None,
        release_resp.data if release_resp.status == 200 else None,
    )
    if not changes:
        if not dry_run:
            cache.update(pending)
        return Result(name, "unchanged", "", notes=notes)

    new_text = build_patched_text(text, record, changes, task_ids, path.name)
    if not dry_run:
        _write_atomic(path, new_text.encode("utf-8"))
        cache.update(pending)  # only remember ETags once the YAML is actually up to date
    return Result(name, "updated", "", _describe_changes(record, changes), notes)


def refresh(data_dir: Path, client: GitHubClient, *, dry_run: bool = False, limit: int | None = None,
            only_repo: tuple[str, str] | None = None, force: bool = False, emit=print) -> RunReport:
    tasks, task_errors = validate_tasks(load_yaml(data_dir / "taxonomies" / "tasks.yaml"))
    if task_errors:
        raise ValueError("; ".join(task_errors))
    task_ids = {t["id"] for t in tasks}
    cache = EtagCache(data_dir / "cache" / "github_etags.json")
    report = RunReport()
    processed = 0

    def record_result(result: Result) -> None:
        report.results.append(result)
        emit(format_result(result, dry_run))

    try:
        # Non-recursive glob: data/tools/drafts/ and anything in subfolders is never read.
        for path in sorted((data_dir / "tools").glob("*.yaml")):
            try:
                text = path.read_bytes().decode("utf-8")
                record = yaml.safe_load(text)
            except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
                record_result(Result(path.stem, "failed", f"could not read YAML ({type(exc).__name__})"))
                continue
            if not isinstance(record, dict):
                record_result(Result(path.stem, "failed", "record is not a YAML mapping"))
                continue
            ref = parse_repo(record.get("repository"))
            if ref is None:
                record_result(Result(path.stem, "skipped", "repository is not a valid github.com owner/repo URL"))
                continue
            if only_repo and (ref[0].lower(), ref[1].lower()) != only_repo:
                continue
            name = f"{path.stem} ({ref[0]}/{ref[1]})"
            if report.stopped:
                record_result(Result(name, "skipped", "run stopped early"))
                continue
            if limit is not None and processed >= limit:
                record_result(Result(name, "skipped", "--limit reached"))
                continue
            processed += 1
            try:
                record_result(_refresh_one(path, text, record, ref[0], ref[1], client, cache, task_ids, dry_run, force))
            except RateLimitStop as exc:
                report.stopped = str(exc)
                record_result(Result(name, "skipped", str(exc)))
            except FatalAPIError as exc:
                report.stopped = str(exc)
                record_result(Result(name, "failed", str(exc)))
            except (RequestFailed, PatchError) as exc:
                record_result(Result(name, "failed", str(exc)))
    finally:
        if not dry_run:
            cache.save()
    return report


def main(argv: list[str] | None = None, *, transport=None, sleep=time.sleep, clock=time.time) -> int:
    parser = argparse.ArgumentParser(description="Refresh GitHub maintenance metadata in ClueMint tool records.")
    parser.add_argument("--dry-run", action="store_true", help="Show exactly which fields would change; write nothing.")
    parser.add_argument("--limit", type=int, metavar="N", help="Process at most N repositories.")
    parser.add_argument("--repo", metavar="owner/repo", help="Refresh one specific repository.")
    parser.add_argument("--force", action="store_true", help="Ignore cached ETags and refresh everything.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be a positive integer")
    only_repo = None
    if args.repo:
        parsed = parse_repo(f"https://github.com/{args.repo}")
        if parsed is None:
            parser.error("--repo must look like owner/repo")
        only_repo = (parsed[0].lower(), parsed[1].lower())

    token = (os.environ.get(TOKEN_ENV) or "").strip() or None  # kept in memory only
    client = GitHubClient(token, transport=transport, sleep=sleep, clock=clock)
    print("Using authenticated GitHub requests." if client.authenticated
          else f"{TOKEN_ENV} is not set: unauthenticated requests (60/hour).")

    try:
        report = refresh(args.data_dir, client, dry_run=args.dry_run, limit=args.limit,
                         only_repo=only_repo, force=args.force)
    except (OSError, ValueError) as exc:
        print(f"ClueMint refresh failed: {exc}", file=sys.stderr)
        return 1
    if only_repo and not report.results:
        print(f"No tool record uses repository {args.repo}.", file=sys.stderr)
        return 1
    print(format_summary(report, client, args.dry_run))
    return 1 if report.count("failed") or report.stopped else 0


if __name__ == "__main__":
    sys.exit(main())
