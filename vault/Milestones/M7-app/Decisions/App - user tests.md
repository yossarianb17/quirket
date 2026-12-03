---
milestone: M7-app
topic: tests a project defines itself
confirmed: partly
---
# App - user tests

## 2026-12-03: a test is a Python function in the project's `tests/` folder

- **What:** `src/quirket/testing.py`. A top-level function in `tests/*.py` whose first argument
  is `t` is a test; its other arguments are its settings (numbers, text, true/false,
  `Literal[...]` choices) and the app's form is made from them. A bench saves it as
  `type = "tests/file.py:function"`.
  - Listing reads the files (`ast`); nothing runs. Running needs the folder to be trusted
    ([[App - project code and trust]]).
  - `t.run(bench, stop, setup, layout)` gives the board after a run: `v`, `d`, `i`, `rf`,
    `sparams`, `gain_db` and `path` at any time of the run, plus the circuit itself. `setup`
    adds blocks (an RF generator) before the run.
  - It reports with `t.number`, `t.check`, `t.table`, `t.curve`, `t.note`, `t.file`. One display
    in the app and one in the report show all of these; neither knows what a test is about.
  - Quirket supplies tools, not verdicts: no net, band, signal or limit is built in.
- **Still to do:** the seven built-in tests as examples written this way; RF sources in benches;
  fixtures and stimulus in a system's bench.
- **Why:** a board can be asked anything; a fixed list of tests cannot keep up.
- **Evidence:** `tests/test_user_tests.py`. Four unrelated questions were answered from project
  files alone (an RF link, gain per band, output power during a switch, UART bytes on rev C).
- **Who decided:** Sam ("the user should have the flexibility to define their tests"; Python and
  built-ins as examples: "1 yes 2 yes"); details: Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: starter tests are skeletons, never tied to a board

- **What:** anything Quirket ships to start a test from is a skeleton: the shape of a kind of
  test, with the user's nets, signals, limits and judgement left to fill in. It names no board,
  net, band or pass limit, and is not a finished test.
- **Why:** a finished example carries one board's way of working into the app.
- **Who decided:** Sam ("they should not be in any way. the examples could have skeletons for
  how to build a type of test, but can't be fully implemented")
- **Supersedes:** "the seven built-in tests as examples" above, as finished tests

## 2026-12-03: writing a test is the main path; built-in tests are a small menu

- **What:** on Test benches, "Your tests" sits under the benches. "+ New test" offers skeletons
  (`src/quirket/app/skeletons.py`); the test is edited in the app under its bench's stimulus,
  beside its settings (made from the code as it is typed), last results and things to insert.
  "Add to bench" keeps it with the bench. The seven built-in tests are one "Quick test" dropdown.
  - The app writes only `tests/NAME.py`, after the folder is trusted, with undo, and never over a
    file changed elsewhere. Checking the text runs nothing. A failed test says its line.
  - A skeleton has no default setting and no check; a test enforces that.
- **Why:** users should write their own tests; ready-made ones are for a quick look.
- **Evidence:** `tests/test_user_tests.py`, `tests/test_viewer_browser.py` (write, run, fix, keep).
- **Who decided:** Sam ("some sort of little quick test menu, but it shouldnt be a big in your face
  thing. a dropdown menu perhaps. really, users should be writing testbenches and we should make
  that process as easy as possible with visualzitions and clear toolchains"); layout: Claude,
  confirmed: no
- **Supersedes:** the "Other tests" page

## 2026-12-03: a bench can feed an RF signal in; a run opens with its signals shown

- **What:** two drive kinds for any net: `{rf = Hz, dbm = power or (t, dBm) points, z0}` (a
  generator) and `{load = ohms}`. Both work in board and system benches, in the form and TOML.
  The viewer opens a run with its RF in and out, the signals that move most, and the board
  coloured by RF power. In that view the other signals on the plot keep their own colour on
  the board, brighter when higher, and digital nets that change are on the plot too. Before, the plot was empty until signals were added by hand. A
  "full window" link opens it outside the app frame.
- **Why:** a transient through linked RF boards moved only the control lines.
- **Evidence:** `tests/test_bench.py` (a 50 ohm divider, exact), `tests/test_viewer_browser.py`.
- **Who decided:** Sam ("I have still never seen the transient run through both boards.
  prioritize that"); how: Claude, confirmed: no
- **Supersedes:** "RF sources in benches" in the to-do above

## History
| date | decision | replaced because | who |
|---|---|---|---|
