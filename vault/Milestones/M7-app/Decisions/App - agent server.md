---
milestone: M7-app
topic: Quirket as an MCP server for agents
confirmed: no
---
# App - agent server

## 2026-12-05: `quirket mcp` serves import, tests, runs and results to any agent

- **What:** Sam approved building an MCP server so any agent can import a board, list its
  tests, run them and read the results, with a guide to the CLI, `quirket.toml` and the result
  files ("Yes let's get the mcp server made").
  - `quirket mcp` (`quirket.mcp_server`) speaks MCP over stdin/stdout, JSON-RPC by hand, no
    new dependency. Tools: `guide`, `import_board`, `describe_project`, `check_pcb`,
    `list_tests`, `run_test`, `get_run`, `list_runs`, `cancel_run`, `read_result`. Each wraps
    the app's workspace and run library, `quirket.testing`, `quirket.results` or the KiCad
    cross-check. Runs go to the project's `runs/`, so the app lists them too.
  - Guide: `src/quirket/agent_guide.md` (written) plus reference topics made from the
    docstrings of `project`, `bench`, `system`, `testing`, `results`, `cli`, so they follow
    the code. Also served as `quirket://guide/<topic>` resources.
  - Trust: the gate on project Python is on, as in the app. Only the user trusts a folder:
    new `quirket trust FOLDER`, or the app. A tool hitting the gate names the folder.
  - Stdout carries only protocol lines; stray writes (project prints, C libraries) go to
    stderr. Tool calls run one at a time, in order.
  - Python boards: `import_board` and `[[board]] block` take `file.py:function` as well as
    `module:function` (before, only modules), so KiCad and Python boards import the same way.
- **Scope:** the server is optional and nothing in the app needs it, so the 2026-12-01
  requirement "we should assume this app won't have AI integration" still holds: the app is
  built for a person without AI.
- **Why:** agents had only the README's per-feature examples and the CLI help. Wrapping the
  existing code keeps one behaviour for the CLI, the app and agents. A hand-written server
  avoids a dependency for about 60 lines of protocol.
- **Evidence:** `tests/test_mcp_server.py` (protocol, every tool on an RC project, a Python
  board in a new workspace, the trust gate, stdout through the real command). Checked by hand
  with the official `mcp` Python client 2.3.0 on rev C: describe (130 parts, 0 unmapped
  without a flag), check_pcb clean, a transient in 13 s, read_result on its .qres.
- **Who decided:** Sam asked for the server ("Yes let's get the mcp server made"); tool set,
  guide and trust handling Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
