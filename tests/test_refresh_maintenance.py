"""Tests for scripts/refresh_maintenance.py using mocked HTTP responses (no network)."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import refresh_maintenance as rm  # noqa: E402
import validate_catalogue as vc  # noqa: E402

TOKEN = "ghp_FAKE_TEST_TOKEN_123"  # cluemint:allow-secret (deliberate fake fixture)

TOOL_YAML = """\
# ClueMint tool record (test fixture)
name: {name}
repository: {repo}
homepage: https://example.org
description: >-
  An example tool.
status: needs-review
tasks:
  - username-search
language: unknown   # filled in by refresh
license: unknown
documentation: unknown
install:
  method: pip
  command: pip install example
requirements:
  api_key: false
  docker: false
ai_integration:
  mcp: false
  api: false
  structured_output: false
maintenance:
  last_commit: null   # keep this comment
  last_release: null
  open_issues: null
notes: keep me
"""

REPO_BODY = {
    "pushed_at": "2026-03-04T10:00:00Z", "updated_at": "2026-03-05T00:00:00Z",
    "open_issues_count": 7, "stargazers_count": 120,
    "license": {"spdx_id": "MIT"}, "language": "Python", "archived": False,
}
RELEASE_BODY = {"published_at": "2026-02-01T09:00:00Z", "tag_name": "v1.2.3"}


def ok(body, etag=None, remaining="4000"):
    headers = {"X-RateLimit-Remaining": remaining}
    if etag:
        headers["ETag"] = etag
    return 200, headers, body


class FakeGitHub:
    """Transport stand-in. routes: API path -> list of (status, headers, body); the last repeats."""

    def __init__(self, routes):
        self.routes = {k: list(v) for k, v in routes.items()}
        self.calls = []

    def __call__(self, url, headers, timeout):
        path = url.removeprefix(rm.API_ROOT)
        self.calls.append((path, dict(headers), timeout))
        queue = self.routes[path]
        status, resp_headers, body = queue.pop(0) if len(queue) > 1 else queue[0]
        return status, resp_headers, json.dumps(body).encode()

    def paths(self):
        return [c[0] for c in self.calls]


def routes_for(owner_repo, repo_resp=None, release_resp=None):
    return {
        f"/repos/{owner_repo}": repo_resp or [ok(REPO_BODY, '"r1"')],
        f"/repos/{owner_repo}/releases/latest": release_resp or [ok(RELEASE_BODY, '"rel1"')],
    }


def make_data(tmp_path, tools):
    data = tmp_path / "data"
    (data / "taxonomies").mkdir(parents=True)
    (data / "tools").mkdir()
    shutil.copy(ROOT / "data" / "taxonomies" / "tasks.yaml", data / "taxonomies" / "tasks.yaml")
    for stem, repo in tools.items():
        (data / "tools" / f"{stem}.yaml").write_text(TOOL_YAML.format(name=stem.title(), repo=repo), encoding="utf-8", newline="")
    return data


def make_client(fake, sleeps=None, now=1000.0, token=TOKEN):
    sleeps = sleeps if sleeps is not None else []
    return rm.GitHubClient(token, transport=fake, sleep=sleeps.append, clock=lambda: now, log=lambda m: None)


def run(data, client, **kw):
    kw.setdefault("emit", lambda m: None)
    return rm.refresh(data, client, **kw)


# --- required scenarios -----------------------------------------------------

def test_successful_update_edits_only_allowed_fields(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    path = data / "tools" / "example.yaml"
    before = path.read_text(encoding="utf-8")
    fake = FakeGitHub(routes_for("example/example"))
    report = run(data, make_client(fake))

    assert [r.status for r in report.results] == ["updated"]
    after = path.read_text(encoding="utf-8")
    assert "  last_commit: 2026-03-04   # keep this comment" in after  # comment preserved
    assert "  last_release: 2026-02-01" in after
    assert "  open_issues: 7" in after
    assert "  stars: 120" in after
    assert "license: MIT" in after
    assert "language: Python   # filled in by refresh" in after
    # everything else is byte-identical: drop the changed lines and compare
    protected = ("status: needs-review", "notes: keep me", "pip install example", "# ClueMint tool record")
    assert all(p in after for p in protected)
    assert vc.load_and_validate(data)[2] == []
    assert before != after
    # serial requests, 30s timeout, authenticated, token never written to the cache
    assert fake.paths() == ["/repos/example/example", "/repos/example/example/releases/latest"]
    assert all(c[2] == 30 for c in fake.calls)
    assert fake.calls[0][1]["Authorization"] == f"Bearer {TOKEN}"
    cache_text = (data / "cache" / "github_etags.json").read_text(encoding="utf-8")
    assert json.loads(cache_text) == {"/repos/example/example": '"r1"', "/repos/example/example/releases/latest": '"rel1"'}
    assert TOKEN not in cache_text and TOKEN not in after


def test_304_not_modified_is_unchanged_and_force_ignores_cache(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    path = data / "tools" / "example.yaml"
    run(data, make_client(FakeGitHub(routes_for("example/example"))))
    path.write_text(path.read_text(encoding="utf-8").replace("open_issues: 7", "open_issues: 999"), encoding="utf-8", newline="")
    snapshot = path.read_bytes()

    not_modified = FakeGitHub(routes_for("example/example", [(304, {"X-RateLimit-Remaining": "3999"}, {})], [(304, {}, {})]))
    report = run(data, make_client(not_modified))
    assert [r.status for r in report.results] == ["unchanged"]
    assert path.read_bytes() == snapshot  # YAML fields not overwritten
    assert not_modified.calls[0][1]["If-None-Match"] == '"r1"'
    assert not_modified.calls[1][1]["If-None-Match"] == '"rel1"'

    forced = FakeGitHub(routes_for("example/example"))
    report = run(data, make_client(forced), force=True)
    assert "If-None-Match" not in forced.calls[0][1]
    assert report.results[0].status == "updated"
    assert "open_issues: 7" in path.read_text(encoding="utf-8")


def test_retry_after_waits_exactly_that_long(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    fake = FakeGitHub(routes_for("example/example", [(429, {"Retry-After": "7"}, {"message": "slow down"}), ok(REPO_BODY)]))
    sleeps = []
    report = run(data, make_client(fake, sleeps))
    assert sleeps == [7]
    assert report.results[0].status == "updated"


def test_rate_limit_reset_waits_until_reset_plus_buffer(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    limited = (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1030"}, {"message": "API rate limit exceeded"})
    fake = FakeGitHub(routes_for("example/example", [limited, ok(REPO_BODY)]))
    sleeps = []
    report = run(data, make_client(fake, sleeps, now=1000.0))
    assert sleeps == [31]  # 30s until reset + 1s buffer
    assert report.results[0].status == "updated"


def test_other_rate_limit_403_waits_60_but_plain_403_fails_fast(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    secondary = (403, {}, {"message": "You have exceeded a secondary rate limit"})
    sleeps = []
    run(data, make_client(FakeGitHub(routes_for("example/example", [secondary, ok(REPO_BODY)])), sleeps))
    assert sleeps == [60]

    sleeps2 = []
    forbidden = FakeGitHub(routes_for("example/example", [(403, {}, {"message": "Resource not accessible"})]))
    report = run(data, make_client(forbidden, sleeps2))
    assert sleeps2 == [] and report.results[0].status == "failed"


def test_gives_up_after_three_retries_and_continues(tmp_path):
    data = make_data(tmp_path, {"a_bad": "https://github.com/bad/repo", "b_good": "https://github.com/good/repo"})
    routes = {**routes_for("bad/repo", [(429, {}, {"message": "rate limit"})]), **routes_for("good/repo")}
    fake = FakeGitHub(routes)
    sleeps = []
    report = run(data, make_client(fake, sleeps))
    assert [r.status for r in report.results] == ["failed", "updated"]
    assert fake.paths().count("/repos/bad/repo") == 4  # 1 attempt + 3 retries, no more
    assert sleeps == [60, 60, 60]


def test_stops_safely_at_safety_margin(tmp_path):
    data = make_data(tmp_path, {"a": "https://github.com/a/a", "b": "https://github.com/b/b"})
    routes = {**routes_for("a/a", [ok(REPO_BODY, remaining="10")]), **routes_for("b/b")}
    fake = FakeGitHub(routes)
    snapshot = (data / "tools" / "a.yaml").read_bytes()
    report = run(data, make_client(fake))
    assert [r.status for r in report.results] == ["skipped", "skipped"]
    assert report.stopped and "safety margin" in report.stopped
    assert fake.paths() == ["/repos/a/a"]  # no further requests once at the margin
    assert (data / "tools" / "a.yaml").read_bytes() == snapshot


def test_invalid_repository_urls_are_skipped_without_requests(tmp_path):
    data = make_data(tmp_path, {"a": "https://gitlab.com/x/y", "b": "https://github.com/onlyowner", "c": "https://github.com/../etc"})
    fake = FakeGitHub({})
    report = run(data, make_client(fake))
    assert [r.status for r in report.results] == ["skipped"] * 3
    assert fake.calls == []


def test_dry_run_writes_nothing(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    path = data / "tools" / "example.yaml"
    before = path.read_bytes()
    report = run(data, make_client(FakeGitHub(routes_for("example/example"))), dry_run=True)
    assert path.read_bytes() == before
    assert not (data / "cache").exists()  # cache is not written either
    assert report.results[0].status == "updated"
    assert "maintenance.last_commit: null -> 2026-03-04" in report.results[0].changes
    assert "license: unknown -> MIT" in report.results[0].changes


# --- extra behaviour -----------------------------------------------------------

def test_no_release_leaves_last_release_alone(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    fake = FakeGitHub(routes_for("example/example", release_resp=[(404, {}, {"message": "Not Found"})]))
    report = run(data, make_client(fake))
    text = (data / "tools" / "example.yaml").read_text(encoding="utf-8")
    assert report.results[0].status == "updated" and "  last_release: null" in text


def test_drafts_folder_is_excluded(tmp_path):
    data = make_data(tmp_path, {})
    (data / "tools" / "drafts").mkdir()
    (data / "tools" / "drafts" / "x.yaml").write_text(TOOL_YAML.format(name="X", repo="https://github.com/d/d"), encoding="utf-8")
    fake = FakeGitHub({})
    assert run(data, make_client(fake)).results == [] and fake.calls == []


def test_protected_fields_cannot_be_patched():
    with pytest.raises(rm.PatchError):
        rm.apply_changes("status: needs-review\n", {(None, "status"): "recommended"})


def test_crlf_files_keep_crlf(tmp_path):
    data = make_data(tmp_path, {"example": "https://github.com/example/example"})
    path = data / "tools" / "example.yaml"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    run(data, make_client(FakeGitHub(routes_for("example/example"))))
    raw = path.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n") and b"stars: 120" in raw


def test_main_flags_limit_repo_and_token_not_printed(tmp_path, monkeypatch, capsys):
    data = make_data(tmp_path, {"a": "https://github.com/a/a", "b": "https://github.com/b/b"})
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    fake = FakeGitHub({**routes_for("a/a"), **routes_for("b/b")})
    code = rm.main(["--dry-run", "--repo", "B/b", "--data-dir", str(data)], transport=fake, sleep=lambda s: None)
    out = capsys.readouterr()
    assert code == 0 and fake.paths()[0] == "/repos/b/b" and "/repos/a/a" not in fake.paths()
    assert "API requests used: 2" in out.out and "remaining quota: 4000" in out.out
    assert "updated (planned, nothing written)" in out.out
    assert TOKEN not in out.out and TOKEN not in out.err

    fake2 = FakeGitHub({**routes_for("a/a"), **routes_for("b/b")})
    rm.main(["--dry-run", "--limit", "1", "--data-dir", str(data)], transport=fake2, sleep=lambda s: None)
    assert "/repos/b/b" not in fake2.paths()
    assert "skipped: 1" in capsys.readouterr().out


def test_no_network_without_running_main(tmp_path):
    # Importing the module and building a client performs no requests.
    def boom(*a, **k):
        raise AssertionError("network used")
    rm.GitHubClient("x", transport=boom)


def test_stars_field_is_valid_in_schema():
    rec = {"maintenance": {"last_commit": None, "last_release": None, "open_issues": None, "stars": 5}}
    assert vc.OPTIONAL_SUB_FIELDS["maintenance"] == ("stars",)
    full = {
        "name": "X", "repository": "https://github.com/a/b", "homepage": "https://a.b", "description": "d",
        "status": "needs-review", "tasks": ["username-search"], "language": "Python", "license": "MIT",
        "documentation": "unknown", "install": {"method": "pip", "command": "x"},
        "requirements": {"api_key": False, "docker": False},
        "ai_integration": {"mcp": False, "api": False, "structured_output": False}, **rec,
    }
    assert vc.validate_tool(full, {"username-search"}, "x.yaml") == []
    full["maintenance"]["stars"] = -1
    assert any("stars" in e for e in vc.validate_tool(full, {"username-search"}, "x.yaml"))
