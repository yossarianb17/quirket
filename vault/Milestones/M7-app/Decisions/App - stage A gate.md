---
milestone: M7-app
topic: stage A gate
confirmed: yes
---
# App - stage A gate

## 2026-12-02: stage A voltage check is A2b (1e-5 V); A2 (1e-9 V) failed and stays in the report

- **What:** The stage A gate said the rev C system (shield + 8 far-end boards + 8 cable
  links) matches the single-board fixture run "same bytes, node voltages within 1e-9 V". The
  run [[Run 20261202-m7a-checks]] gives: bytes identical (64 at 16 receivers), every digital
  edge identical (34 nets, 2.7e-20 s), same step count (18963), hierarchy saved, but node
  voltages differ by up to 1.15e-6 V (TX3_P), so A2 FAILS at 1e-9 V. Proposed: accept the
  gate on A1, A3, A4 plus voltages within 1e-5 V (A2b), and keep A2 in the report.
- **Why:** The two are equivalent circuits, not identical ones. Each far-end board carries
  its own 5 V source (the fixtures share V_FAR), and the return cable is stamped from the
  shield side. Equal-voltage ideal sources and a mirrored lossless line give the same
  solution, but the matrices differ, so Newton stops at a different point inside its
  convergence tolerance (abstol 1e-6 V). The 1e-9 V figure assumed identical circuits; that
  assumption was wrong. Tightening the solver (abstol 1e-12 V, reltol 1e-7) does not shrink
  the gap: step choices diverge (390485 vs 391069 steps) and the worst difference becomes
  19 mV at an edge on F6_TA (an edge moved by a fraction of a step), so a tolerance on
  voltages alone cannot prove "same circuit" here. Making the system identical would mean
  giving up a real board's own supply, which the app's users need.
- **Evidence:** `validation/m7a_checks.py`; `validation/runs/M7-app/20261202-m7a-checks/`;
  tight-tolerance probe run by hand on 2026-12-02 (not saved; numbers above).
- **Who decided:** Sam ("the tolerance is ok", 2026-12-02), on Claude's proposal. A2b's
  1e-5 V was set after the scratch run showed 1.15e-6 V; it stays marked "late" in the run note.
- **Supersedes:** none (stage A gate row in [[M7-app]] now points here)

## History
| date | decision | replaced because | who |
|---|---|---|---|
