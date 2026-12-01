"""Check vault note sizes.

Rules (vault/README - start here.md):
- Summary-layer notes are at most 3.5 KB: milestone notes, baselines, the README,
  the Rules card and any "<name> - summary" note.
- Any note over 15 KB needs a "<name> - summary.md" sibling.

Exit code 1 if anything is listed. Usage: python tools/vault_sizes.py [vault_dir]
"""

from __future__ import annotations

import sys
from pathlib import Path

SUMMARY_LIMIT = 3584
DETAIL_LIMIT = 15360
SUMMARY_NAMES = {"README - start here.md", "Rules card.md"}


def is_summary_layer(path: Path, vault: Path) -> bool:
    rel = path.relative_to(vault)
    if path.name in SUMMARY_NAMES or path.stem.endswith(" - summary"):
        return True
    parts = rel.parts
    # Milestones/<M>/<M>.md is the milestone note
    if len(parts) == 3 and parts[0] == "Milestones" and path.stem == parts[1]:
        return True
    # Baselines are summary layer, except long design sketches
    return len(parts) == 4 and parts[2] == "Baselines" and "sketch" not in path.stem.lower()


def main(argv: list[str]) -> int:
    default = Path(__file__).resolve().parent.parent / "vault"
    vault = Path(argv[1]) if len(argv) > 1 else default
    problems = []
    for note in sorted(vault.rglob("*.md")):
        if "_templates" in note.parts:
            continue
        size = note.stat().st_size
        rel = note.relative_to(vault)
        if is_summary_layer(note, vault) and size > SUMMARY_LIMIT:
            problems.append(f"summary over 3.5 KB ({size} B): {rel}")
        if size > DETAIL_LIMIT and not note.stem.endswith(" - summary"):
            sibling = note.with_name(f"{note.stem} - summary.md")
            if not sibling.exists():
                problems.append(f"over 15 KB without summary sibling ({size} B): {rel}")
    for p in problems:
        print(p)
    if not problems:
        print(f"vault sizes OK ({vault})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
