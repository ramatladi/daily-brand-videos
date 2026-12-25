# Software quality and release policy

This repository follows the Royal RS / Rycefield software quality standard. Reference: https://github.com/ramatladi/rycefield/pull/7 (portfolio standard under review).

- Preserve proven existing tests; do not introduce competing test runners solely for consistency. Prefer Vitest for new JavaScript/TypeScript application logic, Cloudflare Workers-compatible Vitest execution for bindings and runtime behavior, Playwright for browser flows, and native-language tools for other runtimes.
- Each change must include appropriate regression tests. Test authentication, authorization and tenant isolation, data validation, retries, idempotency, failures and negative paths where applicable. Never use live user records, production credentials, or live publication as test fixtures.
- Use a committed dependency lockfile and deterministic installation. Fail the applicable dependency and security gates for unresolved high or critical findings; do not disable checks to pass CI.
- Target at least 85% branch coverage of identified critical business logic and all enumerated critical workflows. Measure evidence; these targets are not claims of current coverage. Add relevant contract, accessibility, performance, security, and mutation checks as risk and applicability warrant.
- Gate DEV, UAT and PROD promotions separately; never bypass checks or auto-promote a QA branch. Use local emulators or isolated environments, review changes, and retain CI and release evidence. Require passing checks before production promotion; coordinate changes to live deployment triggers separately.

## Repository-specific implementation

Enable existing credentialless publisher checks for PRs; no live uploads. Full coverage, additional risk-specific tools and release-gate enforcement require separate evidence; existing checks are not proof of complete compliance.
