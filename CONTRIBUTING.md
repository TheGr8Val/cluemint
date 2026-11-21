# Contributing to ClueMint

Thanks for helping. ClueMint is **human-curated**: automation finds and checks facts, people make
judgments. By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Propose a tool

1. Open an issue with the **ClueMint — propose a tool** template. You will be asked for the repository URL,
   task categories, why it is useful, evidence it is maintained, license, documentation quality, and
   safety / privacy / authorised-use concerns.
2. A proposal can only ask for the status `needs-review` or `experimental`. Contributors cannot ask for
   `recommended`; only a maintainer review can reach it.
3. Prefer facts you can link to. If you do not know something, write `unknown`; do not guess.

Want to add the record yourself? Open a pull request:

1. Copy an existing file in `data/tools/` to `data/tools/<tool-id>.yaml` (the filename is the tool ID).
2. Set `status: needs-review` (or `experimental`). Leave `review` out.
3. Use task IDs from `data/taxonomies/tasks.yaml`.
4. Optionally run `python scripts/refresh_maintenance.py --dry-run --repo owner/repo` to see the
   objective GitHub metadata (dates, issues, stars, license, language).
5. Run the checks below and fill in the pull request template.

## Run the checks

```bash
pip install -r requirements.txt
python scripts/validate_catalogue.py   # YAML schema and status rules
python -m pytest                       # tests
python scripts/check_secrets.py --include-untracked   # no secret-like strings
python scripts/build_catalogue.py      # optional: rebuild site/catalogue.json
```

CI ("ClueMint Validate") runs the first three on every pull request and push to `main`.

## Rules for records

- **Never** set `status: recommended` in a contributor pull request. It needs a maintainer-written
  `review` block (`reviewed_by`, `reviewed_at`), `safety.authorized_use_only: true`, `documentation` of
  `good` or `fair`, and a real license. The validator enforces this.
- No personal data about individuals, and no real-person examples.
- Do not paste API keys, tokens, or cookies anywhere. Use environment variables.
- `site/catalogue.json` is generated; never edit it by hand.
- Install commands are shown to users, so keep them transparent: no obfuscated one-liners and no
  `curl | sh` unless that is the project's only documented method (call it out in `notes`).

## Code changes

Keep dependencies minimal (PyYAML; pytest for tests; Python 3.11+). Add or update tests with each
change. Scripts must stay opt-in for network access and must never print or store secrets.

## Review

A maintainer reviews every pull request. Nothing is merged or published automatically.
See *How review works* and *Maintainer approval rules* in the [README](README.md).
