# ICM integration (issue #5) — upstream assessment

**Upstream.** [RinDig/icm-architect](https://github.com/RinDig/icm-architect)
implements **ICM (Interpretable Context Methodology)** — "folder structure as
agent architecture" (Van Clief & McDermott, arXiv:2603.16021). One agent
reading the right files at the right moment replaces a multi-agent framework:
numbered folders sequence, hierarchy scopes, plain markdown carries state, and
routing files (`AGENTS.md` → catalogs → shelves) point at content.

## Suitability

| Axis | Finding |
|---|---|
| Format | Standard Agent Skills (`SKILL.md` + `references/` + `assets/` + stdlib `scripts/`) → portable to Codex/Claude/Copilot/Cursor and to Companion's own tool harness |
| License | MIT (Copyright (c) 2026 Jake Van Clief) → vendor-friendly |
| Maintenance | Active (pushed Oct 2026), ~11.6k stars, ~1k forks |
| Dependencies | Scripts are standard-library Python only → safe for CI and for the audio box |
| Fit | Its *knowledge bundle* form is exactly the portable shared directory issue #5 asks for |

**Verdict: suitable.** Vendored at pinned commit `8bc2f5610d3843b3ffa31a142effe6b6337fef3c`
under [`skills/icm-architect/`](../skills/icm-architect) with provenance in
[`VENDORED.md`](../skills/icm-architect/VENDORED.md).

## How Companion uses it

- **Vendored skill** — any agent in this repo (or any harness that reads
  Agent Skills) can run the architect skill to build/audit ICM workspaces,
  including restructuring this repo ("ICM this") as the dogfood follow-up.
- **Knowledge bundle** — [`knowledge/`](../knowledge) is the shared,
  portable directory; its format is specified in
  [`docs/KNOWLEDGE_DIR.md`](KNOWLEDGE_DIR.md). It enters through
  `AGENTS.md` and keeps catalogs/shelves/notes per the ICM conventions.
- **First-class harness tools** — `knowledge.search`, `knowledge.read`,
  `knowledge.list` in the issue #3 registry (all low risk). With
  `HARNESS_MODE=approval|auto` the assistant can consult the bundle on
  request; the llm service also injects a compact catalog into the tool
  chain.
- **Maintenance** — `python -m companion.knowledge index|validate`
  (stdlib, mirrors the skill's `scripts/index.py` conventions).

## Scoping & risks

- *"Authorized harnesses"* in v1 = filesystem permissions: the bundle is a
  plain folder; whoever can read the folder can use it. A signed-manifest
  scheme is a possible future layer.
- Upstream drift: pinned vendor drop + `VENDORED.md` update procedure + an
  integrity test pinning the file set.
- Personal data: never place voice samples, `.env` values, or wake-word
  models in the bundle (stated in `knowledge/AGENTS.md`).
