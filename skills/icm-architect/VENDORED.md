# Vendored: icm-architect

- **Source:** https://github.com/RinDig/icm-architect
- **Upstream commit:** `8bc2f5610d3843b3ffa31a142effe6b6337fef3c` (main, fetched 2026-12-13)
- **License:** MIT — Copyright (c) 2026 Jake Van Clief (full text in [`LICENSE](LICENSE)`)
- **Paper:** Interpretable Context Methodology, arXiv:2603.16021

Standard Agent Skills format: [`SKILL.md`](SKILL.md) plus `references/`
(method docs), `assets/templates/` (workspace starters) and `scripts/`
(stdlib-Python link check, index generation, quote check, graph render).
Nothing in this directory depends on Companion; it is the skill an agent
loads to build or audit ICM workspaces, including the repo-local
[`knowledge/`](../../knowledge) directory.

**Assessment (issue #5):** active upstream (pushed Oct 2026), ~11.6k stars,
~1k forks, MIT, stdlib-only tooling → suitable for integration. See
[`docs/ICM.md`](../../docs/ICM.md).

## Updating the vendor drop

1. `git clone --depth 1 https://github.com/RinDig/icm-architect tmp`
2. Replace every file here **except this one** with the upstream contents
   (skip `.git/`).
3. Update the commit hash and date above.
4. Run `python -m pytest tests/test_knowledge.py` — the integrity test pins
   the expected file set.
