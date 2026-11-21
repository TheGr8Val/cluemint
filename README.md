# ClueMint

> **Fresh clues. Curated tools. Clear judgment.**

ClueMint is a continuously refreshed, human-curated catalogue that helps investigators find, evaluate, and responsibly use open-source OSINT tools, investigation workflows, and AI-ready integrations.

*Repository description: ClueMint — OSINT Tool Discovery.* This is a **local MVP**: nothing is deployed.

## How it works

```
data/tools/*.yaml  ──validate──▶  build_catalogue.py  ──▶  site/catalogue.json  ──▶  site/index.html
data/taxonomies/tasks.yaml                                  (generated)               (static, searchable)
```

YAML files are the source of truth. The build validates them, then writes a static JSON catalogue that the site loads.

## Quick start (Python 3.11+)

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python scripts/validate_catalogue.py
python -m pytest
python scripts/build_catalogue.py
python -m http.server 8765 --bind 127.0.0.1 --directory site
# open http://127.0.0.1:8765/
```

## Tool record schema

One YAML file per tool in `data/tools/` (the filename stem is the tool ID).

| Field | Values |
|---|---|
| `name`, `description`, `language`, `license` | non-empty strings |
| `repository`, `homepage` | http(s) URLs |
| `status` | `needs-review` · `experimental` · `recommended` · `unmaintained` · `do-not-automate` |
| `tasks` | non-empty list of IDs from `data/taxonomies/tasks.yaml` |
| `documentation` | `good` · `fair` · `poor` · `unknown` |
| `install` | `method`: `pip` · `docker` · `binary` · `source` · `web`; `command`: string |
| `requirements` | `api_key`, `docker`: booleans |
| `ai_integration` | `mcp`, `api`, `structured_output`: booleans |
| `maintenance` | `last_commit`, `last_release`: ISO date or `null`; `open_issues`: integer or `null`; optional `stars`: integer or `null` |
| `safety` (optional) | `authorized_use_only`: boolean (required if the block exists); `concerns`: list of strings |
| `review` (optional) | `reviewed_by`: name; `reviewed_at`: ISO date; optional `notes` |
| `notes` (optional) | free text |

## Propose a tool

1. Open an issue with the **ClueMint — propose a tool** template. It asks for the repository URL, proposed task categories, why it is useful, evidence that it is maintained, license, documentation quality, safety/privacy/authorized-use concerns, and a proposed status.
2. A proposal can only request `needs-review` or `experimental`. `recommended` is never available to proposals.
3. To add the record yourself, send a pull request following [CONTRIBUTING.md](CONTRIBUTING.md). Write `unknown` instead of guessing.

## How review works

1. **Proposal or PR** arrives. CI ("ClueMint Validate") runs YAML validation, the tests, and a secret-pattern scan, then posts a short summary comment on the pull request.
2. A **maintainer** checks the repository themselves: license, recent activity, documentation, install steps, and what the tool does to targets and to personal data.
3. The maintainer sets the status, fills in `safety` where relevant, and requests changes or approves.
4. A maintainer **merges manually**. Nothing is approved, merged, or published automatically, and auto-merge stays off.

## Status definitions

| Status | Meaning |
|---|---|
| `needs-review` | Listed, but no human judgment has been made. Facts may be incomplete or wrong. Default for every new tool. |
| `experimental` | A human has looked and it is usable, but it is early, unstable, thinly documented, or otherwise uncertain. Use with extra care. |
| `recommended` | A maintainer reviewed it and signed off. The validator requires `review.reviewed_by`, `review.reviewed_at` (ISO date), `safety.authorized_use_only: true`, `documentation` of `good` or `fair`, and a real license. It does **not** mean "safe". |
| `unmaintained` | Abandoned or archived. Kept for reference. |
| `do-not-automate` | Should not be run unattended or through AI agents (for example active scanning, legal exposure, or results that need human interpretation). |

## Responsible-use policy

ClueMint lists tools; it does not authorise what you do with them.

- Use tools only for lawful, **authorised**, proportionate purposes, and follow the laws, platform terms, and privacy rules that apply to you.
- Do not use ClueMint tools to stalk, harass, doxx, or surveil private individuals.
- Treat results as **leads, not proof**. Verify before acting or reporting.
- Collect the minimum personal data needed, protect it, and delete it when done.
- Active tools (scanners, crawlers) touch real systems. Get permission first; prefer passive collection when unsure.
- ClueMint does not list tools whose primary purpose is unauthorised access or credential theft.
- "Recommended" is a maintainer's judgment about quality and fit, never a guarantee of safety or legality.

## Maintainer approval rules

- Every change goes through a pull request. **No direct pushes to `main`, no auto-merge, no auto-approval.**
- CI must pass (validation, tests, secret scan) before merging.
- New tools or edits that stay at `needs-review` / `experimental` need **one maintainer approval**.
- Any change to `recommended` (or *to* any `review` or `safety` block) needs a maintainer who is **not the PR author** to approve it, and the `review` block must name that reviewer.
- Contributors may not approve their own `recommended` change. Scripts (including the refresh script) never set `recommended`.
- Suggested GitHub settings (set these in the repository; they are not applied by this code): branch protection on `main` that requires the "ClueMint Validate" check and one approving review, and auto-merge disabled.

## Refreshing maintenance metadata

`scripts/refresh_maintenance.py` is an **opt-in** utility that updates objective GitHub facts in your tool YAML files. It makes no network requests unless you run it, and it never publishes anything.

```bash
python scripts/refresh_maintenance.py --dry-run --limit 2   # preview, writes nothing
python scripts/refresh_maintenance.py --repo soxoj/maigret  # refresh one repository
python scripts/refresh_maintenance.py                       # refresh everything
python scripts/refresh_maintenance.py --force               # ignore cached ETags
```

| Flag | Effect |
|---|---|
| `--dry-run` | Show exactly which YAML fields would change; write no YAML and no cache. |
| `--limit N` | Process at most N repositories. |
| `--repo owner/repo` | Refresh one specific repository. |
| `--force` | Ignore cached ETags and refetch. |

**Fields it updates:** `maintenance.last_commit` (repo `pushed_at`, or `updated_at`), `maintenance.last_release` (latest release `published_at`), `maintenance.open_issues` (GitHub counts open pull requests here too), `maintenance.stars`, and `license` / `language` **only** when currently `null` or `unknown`.

**Fields it never changes:** `status`, `tasks`, `review`, `safety`, `description`, `install`, `ai_integration`, `notes`, and every other field. It cannot set `recommended`. Edits are made in place, so comments and formatting are preserved, and each edit is re-parsed and re-validated before it is written. Records under `data/tools/drafts/` and non-GitHub URLs are skipped.

**Providing a GitHub token safely.** A token is optional; without one you get 60 requests per hour. For more, use a fine-grained token with **no extra permissions** (public data only) and keep it out of files and shell history:

```powershell
$secure = Read-Host "GitHub token" -AsSecureString
$env:GITHUB_TOKEN = [System.Net.NetworkCredential]::new("", $secure).Password
python scripts\refresh_maintenance.py --dry-run --limit 2
Remove-Item Env:GITHUB_TOKEN        # when finished
```

The script reads `GITHUB_TOKEN` from the environment into memory, uses it only for the request header, and never prints, logs, caches, or writes it. Never commit a token.

**When to run it:** weekly, and before publishing changes. Review the result with `git diff`, then run validation and the build.

### GitHub API rate limits

- Requests are made **one at a time** (no threads), each with a 30-second timeout.
- The script reads `X-RateLimit-Remaining` after every response and **stops safely at 10 or fewer remaining requests**.
- `Retry-After` is honoured exactly. If the quota is exhausted it waits for `X-RateLimit-Reset` plus one second. Other 403/429 rate-limit responses wait 60 seconds.
- Each URL is retried at most 3 times; then the record is marked failed and the run continues.
- ETags are cached in `data/cache/github_etags.json` (git-ignored, no secrets) and sent as `If-None-Match`. A `304 Not Modified` leaves the YAML untouched and counts as unchanged. ETags are saved only after a record is actually written (never in a dry run), so a preview cannot hide a real update. Use `--force` to ignore the cache.
- The run ends with a summary: updated, unchanged, failed, skipped, API requests used, and remaining quota.

## Curation principles

- **Nothing is automatically "recommended" or "safe".** New tools start as `needs-review`.
- **Don't guess.** Unverified facts stay `unknown` / `null`. The two seed records (Maigret, SpiderFoot) are unreviewed.
- **No aggressive scraping, no personal data.** `scripts/discover_candidates.py` does nothing online unless you pass `--online` (one capped GitHub search request) and only prints `needs-review` stubs.

## Project files

[CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [SECURITY.md](SECURITY.md) · [LICENSE](LICENSE) (MIT)

## CI

- `.github/workflows/validate.yml` ("ClueMint Validate") runs on pull requests and pushes to `main`: installs dependencies, validates YAML, runs pytest, fails on secret-like patterns in tracked files, and comments a short summary on same-repo pull requests.
- `.github/workflows/build.yml` ("ClueMint Build") is manual-only and uploads `catalogue.json` as an artifact.
- Neither workflow deploys, approves, or merges anything.
