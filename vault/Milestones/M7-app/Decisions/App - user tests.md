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
  fixtures and stimulus in a system's bench; a "new test" outline in the app.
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

## History
| date | decision | replaced because | who |
|---|---|---|---|
