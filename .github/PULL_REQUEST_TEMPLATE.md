## ClueMint pull request

**What changed?** (new tool record, status change, taxonomy, script, site, docs)

**Related issue / tool proposal:** #

### Contributor checklist
- [ ] `python scripts/validate_catalogue.py` passes
- [ ] `python -m pytest` passes
- [ ] `python scripts/check_secrets.py --include-untracked` passes
- [ ] New tool records use `status: needs-review` or `experimental`
- [ ] Unknown facts are `unknown` / `null`, not guessed
- [ ] No personal data about individuals and no secrets, tokens, or cookies
- [ ] `site/catalogue.json` was not edited by hand

### Only if this PR sets `status: recommended` (maintainers only)
- [ ] `review.reviewed_by` and `review.reviewed_at` (ISO date) are filled in by a maintainer who is **not** the PR author
- [ ] `safety.authorized_use_only: true`, and `safety.concerns` lists the real risks
- [ ] `documentation` is `good` or `fair`, and the license is verified
- [ ] I checked the repository myself; the metadata was not just copied from a script

> Nothing is merged or published automatically. A maintainer must approve and merge.
