# Rules card

1. New milestone when requirements change; new branch for another way to meet them.
2. Every branch gets a verdict: adopted / rejected / parked.
3. Nothing feeds a design conclusion before a validation run against a stated tolerance.
4. Part parameters cite a datasheet revision.
5. Results and reports name their commit hash.
6. Scripts generate netlists, benches, plots, reports. Never hand-edit outputs.
7. Plot both ends of a sweep before a long batch.
8. Record decisions the same turn: detail + summary + log row. Sam's only if Sam said it.
9. Summary notes at most 3.5 KB; notes over 15 KB get a summary sibling. Run `tools/vault_sizes.py`.
10. Code changes go through PRs; main stays green.
11. No design files of Sam's boards in the repo (KiCad, Gerbers, layouts, or results derived from them); rev C is the only example board. Examples use synthetic circuits or vendor parts.
