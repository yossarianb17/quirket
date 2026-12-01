# Decisions: RF / viewer mode

## 2026-12-01: RF power traces on the timeline, one stored snapshot per RF state at the cursor

- **What:**
  - *Saved run.* A `.qres` with an envelope also holds the RF times and complex node
    envelopes. It holds the state index per sample, and one S-parameter snapshot per
    distinct RF state, at 241 points from 0.25 fc to 1.75 fc. Ports are the RF sources and
    loads. Loaded as `SavedResult.rf`.
  - *Net list.* RF nets appear as `rf:NET` under "RF power", with the key letter P, drawn in
    dBm (power into 50 ohm) on the same time axis as logic and analog rows.
  - *RF snapshot pane.* Shown beside the waveforms when the run has RF. It plots |S_ij| (or
    phase) against frequency for the state at cursor A, marks the carrier, and lists the
    values there. It follows the cursor while it is dragged or played. The default view is
    every entry seen from port 1.
  - *Default rows.* `meta["view"]` (`nets`, `a`) saved with a run picks the rows and the
    cursor opened first. Otherwise the RF port nets open.
  - *HTML export.* `quirket view --html` packs the same data, and the page answers
    `/api/snap` itself.
- **Why:**
  - Stored snapshots keep the saved page and the server free of the circuit (a saved run
    has no netlist to re-solve) and make the cursor instant.
  - The states are few: switch and bias changes, not samples (57 in the front-end example).
  - dBm is the unit RF people read.
  - Sam wants to see the features in the program.
- **Evidence:** check B5 in [[Run 20261201-m6b2-checks]] (page vs saved result within 1.4e-14);
  example page in project files (quirket/rf_front_end_viewer.html).
- **Who decided:** Sam asked to see the features in the program ("id like to see the new
  features on the program"). Design: Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
