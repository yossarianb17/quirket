# Decision log

One row per decision, appended, never rewritten. Detail lives in the milestone's `Decisions/`.
`who` is Sam only when Sam made the call; otherwise the proposer plus `confirmed: no`.

| date | milestone | subsystem | decision | evidence | who |
|---|---|---|---|---|---|
| 2026-12-01 | M0-setup | process | Code lives in a new private GitHub repo `yossarianb17/quirket`; the vault lives inside it at `vault/` | Scope doc open questions 1 and 2 | Sam ("new rep / quirket i guess. private under me") |
| 2026-12-01 | M0-setup | process | No license for now (all rights reserved while private); revisit if the code goes public | Scope doc open question 2 | Sam (deferred until going public) |
| 2026-12-01 | M0-setup | core | Solver core is option B: our own MNA solver, implicit (trapezoidal / Gear-2), Newton for nonlinear parts, variable step with breakpoints. ngspice is the test reference only | [[Core - solver]]; scope doc section "Architecture options" | Sam ("lets do it") |
| 2026-12-01 | M0-setup | process | Milestones M0-setup and M1-RS422-channel created | Scope doc roadmap | Claude, confirmed: no |
| 2026-12-01 | M0-setup | pin API | Pin API sketch v0.1 drafted for review (not adopted) | [[Pin API sketch]] | Claude, confirmed: no |
| 2026-12-01 | M0-setup | pin API | Pin API sketch v0.1 adopted as the phase 1 baseline, with the recommended defaults for the six review questions; M0 gate passed | [[Pin API]] | Sam ("Signed off") |
