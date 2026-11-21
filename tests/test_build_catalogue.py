"""ClueMint tests: validation, build output, and candidate discovery."""
import copy
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_catalogue as bc  # noqa: E402
import discover_candidates as dc  # noqa: E402
import validate_catalogue as vc  # noqa: E402

TASK_IDS = {"username-search", "domain-and-dns"}
FIXED_NOW = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc)


def good_record() -> dict:
    return {
        "name": "Example",
        "repository": "https://github.com/example/example",
        "homepage": "https://example.org",
        "description": "An example tool.",
        "status": "needs-review",
        "tasks": ["username-search"],
        "language": "Python",
        "license": "MIT",
        "documentation": "unknown",
        "install": {"method": "pip", "command": "pip install example"},
        "requirements": {"api_key": False, "docker": False},
        "ai_integration": {"mcp": False, "api": False, "structured_output": True},
        "maintenance": {"last_commit": dt.date(2026, 1, 1), "last_release": None, "open_issues": 3},
    }


def make_data_dir(tmp_path: Path, records: dict[str, dict] | None = None) -> Path:
    data = tmp_path / "data"
    (data / "taxonomies").mkdir(parents=True)
    (data / "tools").mkdir()
    shutil.copy(ROOT / "data" / "taxonomies" / "tasks.yaml", data / "taxonomies" / "tasks.yaml")
    for stem, rec in (records if records is not None else {"example": good_record()}).items():
        (data / "tools" / f"{stem}.yaml").write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
    return data


# --- validation -----------------------------------------------------------

def test_good_record_is_valid():
    assert vc.validate_tool(good_record(), TASK_IDS, "x.yaml") == []


@pytest.mark.parametrize(
    "mutate, fragment",
    [
        (lambda r: r.update(status="great"), "'status' must be one of"),
        (lambda r: r.update(tasks=["nope"]), "unknown task id 'nope'"),
        (lambda r: r.update(tasks=[]), "non-empty list"),
        (lambda r: r.update(repository="javascript:alert(1)"), "http(s) URL"),
        (lambda r: r.update(documentation="excellent"), "'documentation' must be one of"),
        (lambda r: r.update(surprise=1), "unknown field 'surprise'"),
        (lambda r: r["install"].update(method="magic"), "'install.method' must be one of"),
        (lambda r: r["requirements"].update(docker="yes"), "must be true or false"),
        (lambda r: r["maintenance"].update(open_issues=-1), "non-negative integer"),
        (lambda r: r["maintenance"].update(last_commit="yesterday"), "ISO date"),
        (lambda r: r.pop("license"), "missing required field 'license'"),
    ],
)
def test_bad_records_are_rejected(mutate, fragment):
    rec = copy.deepcopy(good_record())
    mutate(rec)
    errors = vc.validate_tool(rec, TASK_IDS, "x.yaml")
    assert any(fragment in e for e in errors), errors


def recommended_record() -> dict:
    rec = good_record()
    rec.update(
        status="recommended",
        documentation="good",
        review={"reviewed_by": "A. Reviewer", "reviewed_at": "2026-01-05"},
        safety={"authorized_use_only": True, "concerns": ["Active requests to third-party sites."]},
    )
    return rec


def test_recommended_requires_human_review_and_safety_sign_off():
    bare = good_record()
    bare["status"] = "recommended"
    errors = vc.validate_tool(bare, TASK_IDS, "x.yaml")
    for fragment in ("review.reviewed_by", "review.reviewed_at", "safety.authorized_use_only", "documentation must be"):
        assert any(fragment in e for e in errors), (fragment, errors)
    assert vc.validate_tool(recommended_record(), TASK_IDS, "x.yaml") == []


@pytest.mark.parametrize(
    "mutate, fragment",
    [
        (lambda r: r["review"].update(reviewed_by="  "), "review.reviewed_by"),
        (lambda r: r["review"].pop("reviewed_by"), "review.reviewed_by"),
        (lambda r: r["review"].update(reviewed_at="last week"), "review.reviewed_at"),
        (lambda r: r["review"].pop("reviewed_at"), "review.reviewed_at"),
        (lambda r: r["safety"].update(authorized_use_only=False), "safety.authorized_use_only must be true"),
        (lambda r: r.pop("safety"), "safety.authorized_use_only must be true"),
        (lambda r: r.update(documentation="poor"), "documentation must be good or fair"),
        (lambda r: r.update(documentation="unknown"), "documentation must be good or fair"),
        (lambda r: r.update(license="unknown"), "license must be present"),
        (lambda r: r.update(license=""), "license"),
    ],
)
def test_recommended_rejected_when_any_requirement_missing(mutate, fragment):
    rec = recommended_record()
    mutate(rec)
    errors = vc.validate_tool(rec, TASK_IDS, "x.yaml")
    assert any(fragment in e for e in errors), errors


def test_recommended_accepts_fair_docs_and_date_objects():
    rec = recommended_record()
    rec["documentation"] = "fair"
    rec["review"]["reviewed_at"] = dt.date(2026, 1, 5)
    assert vc.validate_tool(rec, TASK_IDS, "x.yaml") == []


def test_safety_and_review_shapes_are_checked_for_every_status():
    rec = good_record()
    rec["safety"] = {"authorized_use_only": "yes", "concerns": "none"}
    rec["review"] = {"reviewed_at": "nope", "bogus": 1}
    errors = " | ".join(vc.validate_tool(rec, TASK_IDS, "x.yaml"))
    assert "authorized_use_only" in errors and "concerns" in errors
    assert "reviewed_at" in errors and "review.bogus" in errors


def test_shipped_data_is_valid_and_not_auto_recommended():
    tasks, tools, errors = vc.load_and_validate(ROOT / "data")
    assert errors == []
    assert {t["id"] for t in tools} >= {"maigret", "spiderfoot"}
    for tool in tools:
        assert tool["status"] != "recommended"
        assert tool["status"] == "needs-review"


def test_duplicate_names_are_reported(tmp_path):
    data = make_data_dir(tmp_path, {"a": good_record(), "b": good_record()})
    _, _, errors = vc.load_and_validate(data)
    assert any("duplicate tool name" in e for e in errors)


def test_invalid_yaml_is_reported(tmp_path):
    data = make_data_dir(tmp_path, {})
    (data / "tools" / "broken.yaml").write_text("name: [unclosed", encoding="utf-8")
    _, _, errors = vc.load_and_validate(data)
    assert any("invalid YAML" in e for e in errors)


# --- build ----------------------------------------------------------------

def test_build_shape_and_metadata(tmp_path):
    cat = bc.build_catalogue(make_data_dir(tmp_path), now=FIXED_NOW)
    assert cat["meta"]["project"] == "ClueMint"
    assert cat["meta"]["title"] == "ClueMint — OSINT Tool Discovery"
    assert cat["meta"]["tagline"] == "Fresh clues. Curated tools. Clear judgment."
    assert cat["meta"]["generated_at"] == "2026-01-02T03:04:05Z"
    assert cat["meta"]["tool_count"] == 1
    tool = cat["tools"][0]
    assert tool["id"] == "example"
    assert tool["maintenance"]["last_commit"] == "2026-01-01"  # date serialised as ISO string
    json.dumps(cat)  # must be JSON-serialisable


def test_build_counts_tasks_and_sorts_tools(tmp_path):
    b = good_record(); b["name"] = "Zeta"; b["tasks"] = ["domain-and-dns"]
    a = good_record(); a["name"] = "alpha"
    cat = bc.build_catalogue(make_data_dir(tmp_path, {"zeta": b, "alpha": a}), now=FIXED_NOW)
    assert [t["name"] for t in cat["tools"]] == ["alpha", "Zeta"]
    counts = {t["id"]: t["tool_count"] for t in cat["tasks"]}
    assert counts["username-search"] == 1 and counts["domain-and-dns"] == 1


def test_build_never_invents_recommended_status():
    cat = bc.build_catalogue(ROOT / "data", now=FIXED_NOW)
    assert all(t["status"] != "recommended" for t in cat["tools"])


def test_build_fails_on_invalid_data(tmp_path):
    bad = good_record(); bad["status"] = "recommended"  # no review/safety sign-off
    with pytest.raises(bc.CatalogueError):
        bc.build_catalogue(make_data_dir(tmp_path, {"bad": bad}), now=FIXED_NOW)


def test_main_writes_output_file(tmp_path):
    out = tmp_path / "out" / "catalogue.json"
    assert bc.main(["--data-dir", str(make_data_dir(tmp_path)), "--output", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["meta"]["project"] == "ClueMint"


def test_main_returns_nonzero_on_invalid_data(tmp_path, capsys):
    bad = good_record(); bad["tasks"] = ["nope"]
    out = tmp_path / "catalogue.json"
    assert bc.main(["--data-dir", str(make_data_dir(tmp_path, {"bad": bad})), "--output", str(out)]) == 1
    assert not out.exists()
    assert "unknown task id" in capsys.readouterr().err


# --- discovery ------------------------------------------------------------

def test_discovery_stubs_are_needs_review_and_skip_known():
    payload = {"items": [
        {"name": "new-tool", "html_url": "https://github.com/a/new-tool", "description": "x",
         "license": {"spdx_id": "MIT"}, "language": "Go", "pushed_at": "2026-02-03T10:00:00Z", "open_issues_count": 4},
        {"name": "maigret", "html_url": "https://github.com/soxoj/maigret/"},
        {"name": "old", "html_url": "https://github.com/a/old", "archived": True},
        {"name": "forked", "html_url": "https://github.com/a/forked", "fork": True},
    ]}
    stubs = dc.parse_candidates(payload, dc.known_repositories(ROOT / "data"))
    assert [s["name"] for s in stubs] == ["new-tool"]
    assert stubs[0]["status"] == "needs-review"
    assert stubs[0]["maintenance"]["last_commit"] == "2026-02-03"
    assert "owner" not in json.dumps(stubs)  # public repo metadata only


def test_discovery_requires_explicit_source(capsys):
    assert dc.main([]) == 2  # no network call without --online / --input
    assert "no source selected" in capsys.readouterr().err


def test_discovery_offline_input(tmp_path, capsys):
    sample = tmp_path / "s.json"
    sample.write_text(json.dumps({"items": [{"name": "t", "html_url": "https://github.com/a/t"}]}), encoding="utf-8")
    assert dc.main(["--input", str(sample)]) == 0
    stubs = yaml.safe_load(capsys.readouterr().out)
    assert stubs[0]["repository"] == "https://github.com/a/t"
