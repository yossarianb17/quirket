---
milestone: M7-app
topic: stage F, the rest of the Parts and Results plan
confirmed: no
---
# App - parts and results

## 2026-12-02: parts take a library part, an S-parameter file or are left out; Results gain BER and a report

- **What:** Sam chose "Finish the plan (Parts, Results)" as the app's next stage.
  - `[blocks]` entries (one table, checked before every other mapping rule) now take four
    forms: a block (`"file.py:Class"`), a library part (`{ part = "AM26C31" }`), a
    Touchstone file (`{ touchstone = "x.s2p", ports = { 1 = "3", 2 = "6" } }`, port k between
    that pin and GND) or `"skip"` / `{ skip = "reason" }`. Each has its own rule name in the
    mapping report (project block, part library, S-parameters, skipped in the project). The
    app's part panel offers all of them, plus "back to the automatic match"; a choice whose
    rule would fail is refused and the file left as it was. In a system the entry sits in the
    board's table (`blocks.R1 = ...`), paths relative to the system file.
  - BER test: `quirket.comms.ber_table` on S21 between two nets of the built circuit
    (QPSK / BPSK, rates, band, noise figure of the receiving chain, target BER). S-parameter
    files are held flat past their data (`Network.extended`) and rows that depend on that are
    marked "past the data" (M6 E8, `unknown_tol_db = 0.5`). Ports default to the chain's open
    ends.
  - Report: "Make the report" writes `report.html` in the run folder from the manifest only
    (what, parameters, project, Quirket commit, times, tables, inline SVG charts); it prints
    to PDF from a browser.
- **Why:** these were the plan's remaining Parts and Results items ([[App - plan]]). Reusing
  the comms library keeps one BER implementation, validated in M6 E1.
- **Evidence:** [[Run 20261202-m7g-checks]] (BER from the app = comms library exactly; ideal
  path ISI loss within 0.01 dB; rev C with U1..U4 given library parts by hand = the automatic
  run exactly; report numbers = manifest). `tests/test_app.py` (each model kind, refusals,
  undo; BER and report through two thrus).
- **Who decided:** stage choice: Sam (picked "Finish the plan (Parts, Results)"); design:
  Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | as above | first entry | Sam (stage), Claude (design), confirmed: no |
