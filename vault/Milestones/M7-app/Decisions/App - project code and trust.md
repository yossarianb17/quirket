---
milestone: M7-app
topic: running a project's own Python safely
confirmed: partly
---
# App - project code and trust

## 2026-12-03: a project's Python runs after the user trusts its folder, once per computer

- **What:** A project's own Python (blocks, fixtures, stimulus, boards, and the user tests to
  come) runs with no warning per run, inside these guardrails (`src/quirket/trust.py`):
  - The app and viewer run none of it until the user trusts the folder, asked once and kept in
    `~/.quirket/trusted.json`. Opening a folder runs nothing from it. Runs, in their own
    process, have the same gate. A folder the app creates is trusted.
  - Trust covers the folder and its subfolders, not `imports/` (dropped files): each folder
    there is trusted on its own. The home folder and drive roots are refused.
  - `module:name` in a project file: without trust, only Quirket's own blocks and boards.
  - The app writes no Python into an untrusted folder.
  - The server needs the user's key (`~/.quirket/server.key`): the start link sets it as an
    HttpOnly, SameSite cookie; scripts send `X-Quirket-Key`. The older guards stay
    (127.0.0.1, Host, `X-Quirket`).
  - Pages run only their own script files (Content-Security-Policy), so text in a project
    cannot act as a script.
  - A run never imports from, and git and kicad-cli are never taken from, the folder the app
    was started in (`python -P`; full paths).
- **Not covered:** this is a gate, not a sandbox. Code in a trusted folder has the user's full
  rights, also when it changes later (a git pull, say). `quirket run` and library use have no
  gate: there the user named the project to run.
- **Why:** tests become user Python ([[App - test benches]] scope), so running code is the
  feature; what must not happen is code running because a folder was opened, a page was
  visited, or a file named it. A real Python sandbox would block numpy and file access too.
- **Evidence:** `tests/test_trust.py`, the trust dialog in `tests/test_viewer_browser.py`.
- **Who decided:** Sam ("yes, but there should be some guardrails that stop general RCE through
  the app I don't want an irresponsible program"); mechanism: Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
