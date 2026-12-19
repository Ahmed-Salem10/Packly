# Security policy

## Reporting a vulnerability

Please **do not** open a public issue, pull request or discussion for a
suspected vulnerability.

Report it privately through GitHub's private vulnerability reporting
(the repository's **Security** tab, then **Report a vulnerability**). If that
option is not shown, it has not been enabled yet: open a public issue that
says only that you have a security report and asks for a private contact,
with no technical details, and a maintainer will reply with one.

Please include:

- what is affected (endpoint, page, component, version or commit);
- steps to reproduce, and what an attacker gains;
- whether you believe it is being exploited.

Never include real user data, credentials or anyone else's personal
information in a report. Test only against your own accounts and data; do not
run denial-of-service, spam, social-engineering or physical tests.

## What to expect

- Acknowledgement of the report.
- An assessment, and a fix or mitigation plan for confirmed issues.
- Credit in the release notes if you want it.

Response times are best effort: Packly is maintained by a small team and has
no paid bug bounty.

## Supported versions

Only the latest commit on `main` receives security fixes.

## Scope notes

- Secrets are never committed: configuration is read from the environment at
  runtime and production refuses unsafe settings at startup.
- Dependencies are pinned (lockfiles, digest-pinned base images, SHA-pinned
  GitHub Actions) and checked in CI; see `security/` and
  `.github/dependabot.yml`.
