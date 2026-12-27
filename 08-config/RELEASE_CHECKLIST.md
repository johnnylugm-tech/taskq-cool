# RELEASE_CHECKLIST — taskq-cool

> Release **candidate** at commit `c26863c`, rendered by the framework on 2026-12-27
> from its own records. The first table states what the framework measured; the
> PENDING-HUMAN items are not verified by the framework, and this document does not
> claim the release was approved or deployed.

## Framework-verified

| Item | State | Source |
|------|-------|--------|
| Phases P1–P7 completed | P1–P7 recorded | `.methodology/state.json` phase_completed |
| Gate 4 | PASS (composite 98.302) | `.methodology/gate4_result.json` |
| Confirmed critical/high findings | 0 unresolved | `.methodology/bug_hunt_report.json` |
| Confirmed medium/low findings (do not block a gate) | 5 medium, 3 low open | `.methodology/bug_hunt_report.json` |
| CI green on the release commit | enforced at the P8 exit: advance-phase refuses Phase 8 until push-milestone p8 has landed on a green build (exit 51) | `.methodology/state.json` last_milestone_head.p8 |
| Residual risks | listed and dispositioned by the project, not judged here | `07-risk/RISK_REGISTER.md` |

## PENDING-HUMAN — not verified by the framework

- [ ] Final sign-off approved by a named person
- [ ] Production environment provisioned
- [ ] Rollback plan exercised

## Human Context (P8 append)

- **Deployment runbook URL**: none exists. The in-repository references are `08-config/CONFIG_RECORDS.md` (configuration and Rollback SOP) and the `verify-system` target in `Makefile`.
- **Rollback owner and on-call**: Project owner (role). No individual and no on-call rotation are assigned; PENDING-HUMAN.
- **Post-release monitoring dashboard**: none exists. Available signals are `GET /healthz`, `GET /readyz` and `GET /v1/metrics` (admin scope). No alert thresholds are configured.
- **Customer comms template** (draft, not approved or sent):

  > Subject: taskq-cool release notice
  >
  > We plan to release taskq-cool on [date and time]. What changes: first release of the task queue API. Expected impact: [impact]. Known limitations are listed in the release notes. Contact: [name and address].
