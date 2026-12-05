# Security policy

## Reporting a vulnerability

Please do not open a public issue. Report it privately through
[GitHub security advisories](https://github.com/ahmershahdev/daftar/security/advisories/new). Include the affected
URL or file, steps to reproduce, and the impact you expect.

You will get an acknowledgement within 3 working days and a fix or mitigation plan within 14. We credit reporters
in the release notes unless you ask us not to.

## Supported versions

Only the `main` branch is supported until the first release.

## Scope

In scope: this repository and any deployment of it run by the maintainers.
Out of scope: denial of service by volume, findings from automated scanners without a working proof, and issues in
third-party sites that Daftar links to or archives.

## Safe harbour

We will not take action against research done in good faith that stays within this scope, avoids privacy
violations and data destruction, does not degrade the service, and gives us reasonable time to fix the issue before
it is disclosed. Test against your own local copy (see the README quick start) rather than a live deployment
whenever you can.

## What the project already does

See the security table in the [README](README.md#security), the [operations guide](docs/operations.md) for
deployment hardening, and the
[Security architecture](https://github.com/ahmershahdev/daftar/wiki/Security-architecture) wiki page.

Automated checks on every pull request: pip-audit, Bandit, CodeQL, gitleaks over the full history and a Trivy scan of
the container image. Secret scanning with push protection, Dependabot alerts and security updates are enabled on
the repository.
