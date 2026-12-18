# Design sitemap (EGM artifacts)

Index of spec-driven-design artifacts for **Live Meteor Shower Tracker**.
Protocol: Elephant (context-holding drafter) → Goldfish (fresh zero-context reviewers) →
human approval → implementation → drift checks. See
https://github.com/google/elephant-goldfish-model for the method.

| Artifact | Purpose | Status |
| --- | --- | --- |
| `PROJECT_CONTEXT.md` | Elephant context loader: project overview + module map for drafting sessions and reviewers | active |
| `highlights-export/concepts_brief.md` | EGM cycle #1 brainstorm: idea, users, constraints, decisions | done |
| `highlights-export/design_draft.md` | EGM cycle #1 design (revised post-Goldfish; see §9 decisions log) | implemented |
| `watchdog/concepts_brief.md` | EGM cycle #2 brainstorm: silent-hang / crash-loop / exit-code gaps | done |
| `watchdog/design_draft.md` | EGM cycle #2 design: heartbeat + stall watchdog + crash breaker (revised post-Goldfish; §9 decisions log) | implemented |

Review reports (when produced): `zoom_out_report.md`, `comprehension_report.md`,
`critic_report.md`, `implementation_readiness_report.md`,
`consolidated_review_report.md`, `goldfish_review_report.md` — written next to the
design they review.