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
11. No board design files (KiCad, Gerbers, layouts) in the repo; rev C is the one example board.
12. The app is the goal: tools are general (any board, any stackup); example boards only validate them.
13. Generic app: any test the engine can run, any board it can import. Board-specific behaviour
    (stimulus, states, fixtures, checks) is user-defined in the project, never coded in `src/`.
