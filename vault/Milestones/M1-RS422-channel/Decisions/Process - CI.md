# Decisions: process / CI

## 2026-12-01: GitHub Actions runs ruff, pytest (with ngspice) and the vault size check

- **What:** `.github/workflows/ci.yml` on every PR and push to main: Python 3.13, apt ngspice +
  libngspice0, `pip install -e .[dev,plot,reference]` with ruff pinned to 0.16.9, then
  `ruff check .`, `pytest -q` (reference benches included), `python tools/vault_sizes.py`.
- **Why:** CLAUDE.md asks to keep main green with pytest and ruff; the reference benches need
  ngspice to mean anything. Ruff is pinned because newer ruff releases enable more rules.
- **Evidence:** `.github/workflows/ci.yml`.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
