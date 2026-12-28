# Replaying Stage 2.5

Run `python3 benchmarks/docking_search_v2/step11_w2_archive.py` from the repository root before using the frozen W2 scripts. Stage 2.5 unit tests do this automatically. The two ignored TSVs in the 2.5.1 W2 panel are restored from gzip after size and SHA-256 verification. A conflicting copy causes an error and is left untouched.

Protocol ancestry checks require the original W2 submission history. In a single-branch clone, fetch `git fetch origin refs/heads/codex/step11-stage25-evidence:refs/remotes/origin/codex/step11-stage25-evidence`. Unshallow shallow clones first. Full local replay also requires the original audit caches.

The Stage 2.2.2 exposure snapshot predates these 81 nested JSON files. The live regression checks the 22 additional overlap records including their per-set membership. These are audit observations, not independent validation data.
