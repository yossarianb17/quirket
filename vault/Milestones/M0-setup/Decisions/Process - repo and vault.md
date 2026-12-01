# Decisions: process / repo and vault

## 2026-12-01: Private repo yossarianb17/quirket, vault inside it, no license yet

- **What:** Code in a new private GitHub repo `yossarianb17/quirket`. The knowledge vault lives
  in the repo at `vault/`, versioned with the code. No license file: all rights reserved while
  the repo is private.
- **Why:** Notes and code change together; one place to look. A license only matters once
  others can see the code.
- **Evidence:** Scope doc open questions 1 and 2.
- **Who decided:** Sam, 2026-12-01: "new rep / quirket i guess. private under me idk what
  license means". License deferred after it was explained; revisit if the code goes public.
- **Supersedes:** none

## 2026-12-01: Repository public, MIT license

- **What:** `yossarianb17/quirket` becomes public. License: MIT, copyright Samuel Robbins (the
  repo owner), `LICENSE` at the root and `license = "MIT"` in `pyproject.toml`.
- **Why:** Sam wants colleagues to install and use it without being added one by one. MIT is
  the shortest permissive license and the one most Python tools use; it lets anyone use,
  change and share the code, keeps the copyright notice, and gives no warranty.
- **Evidence:** before switching, the files and full git history were scanned for keys,
  tokens, passwords and private files (none found). Sam's own commits carry his git author
  email, which becomes visible.
- **Who decided:** going public: Sam, 2026-12-01: "we might as well make the repo public, I
  imagine that's the easiest way to make it accessible. whatever the appropriate license is
  fine i guess". MIT over other licenses: Claude, confirmed: no.
- **Supersedes:** the entry above (private, no license).

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | public, MIT | Sam wants it easy to share | Sam (public), Claude (MIT, confirmed: no) |
