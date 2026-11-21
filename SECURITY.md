# ClueMint Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private reporting instead:
the repository's **Security** tab → **Report a vulnerability**. (Maintainers: enable *Private
vulnerability reporting* in the repository settings so this works.)

Include what you found, how to reproduce it, and the potential impact. We aim to acknowledge reports
within 7 days and will credit reporters who want credit.

## In scope

- The scripts in `scripts/` (validation, build, refresh, candidate discovery, secret scan).
- The static site in `site/` (for example script injection through catalogue data).
- The CI workflows in `.github/workflows/`.
- Catalogue entries that point to a malicious or compromised repository, or that contain unsafe install
  commands. Report these privately if exploitation is possible, otherwise open a tool issue.

## Out of scope

- Vulnerabilities in the third-party tools ClueMint lists. Report those to the tool's own maintainers.
- Findings that require physical access or social engineering of maintainers.

## Handling secrets

- ClueMint never needs a secret committed to the repository. The only credential it can use is an
  optional `GITHUB_TOKEN` environment variable for the maintenance refresh script; it is kept in memory
  only and is never logged or written to disk.
- CI fails if a secret-like pattern appears in tracked files. If you ever commit a real secret, **revoke
  it immediately**; deleting it from a later commit does not remove it from history.

## Supported versions

Only the current `main` branch is supported.
