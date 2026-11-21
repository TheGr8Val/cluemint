# ClueMint — project guide

ClueMint — OSINT Tool Discovery. *Fresh clues. Curated tools. Clear judgment.*
A human-curated catalogue of open-source OSINT tools, workflows, and AI-ready integrations.

## Rules (do not break)
- YAML in `data/` is the source of truth. `site/catalogue.json` is generated — never hand-edit it.
- Never set `status: recommended` automatically. It requires a human `review` block
  (`reviewed_by`, `reviewed_at`), `safety.authorized_use_only: true`, documentation `good`/`fair`, and a
  real license; the validator enforces this. No tool is ever labelled "safe".
- `scripts/refresh_maintenance.py` may only touch maintenance.*, license, language (when unknown). It must
  never edit status, tasks, review, safety, description, install, ai_integration, or notes.
- Never read, print, log, cache, or commit the GITHUB_TOKEN. Do not enable auto-merge or auto-approval.
- Do not guess facts. Use `unknown` / `null` for anything unverified. New tools start as `needs-review`.
- No aggressive scraping and no personal data. `discover_candidates.py` makes network calls only with
  `--online` (one capped request) and only reads public repo metadata.
- Local MVP only: no deployment steps.
- Python 3.11+, minimal dependencies (PyYAML; pytest for tests).
- Use the name "ClueMint" consistently (README, site, workflow, metadata, templates, generated JSON).

## Commands
```
python scripts/validate_catalogue.py   # validate YAML
python scripts/build_catalogue.py      # write site/catalogue.json
python -m pytest                       # tests
python scripts/check_secrets.py --include-untracked   # secret-like pattern scan
python scripts/refresh_maintenance.py --dry-run --limit 2   # opt-in; makes GitHub API requests
python -m http.server 8765 --bind 127.0.0.1 --directory site   # serve locally
```

## Layout
`data/taxonomies/tasks.yaml` task IDs · `data/tools/*.yaml` one file per tool (filename stem = tool id) ·
`scripts/` validate/build/discover · `site/` static searchable UI · `tests/` pytest.
