# The shared knowledge directory (issue #5)

`KNOWLEDGE_DIR` (default `./knowledge`) is a **portable** knowledge bundle:
plain folders + markdown in the ICM knowledge-bundle form. It carries no
Companion-specific runtime — any harness, model, editor, or person can
discover, understand and use it (issue #5, AC2). Companion, Codex, Claude,
Copilot, Cursor: same directory, same rules.

## Layout

```
knowledge/
  AGENTS.md            entry file: what this is, where things live, how to route
  _index.md            generated catalog (python -m companion.knowledge index)
  <shelf>/             one topic per folder, e.g. companion/, methods/
    CONTEXT.md         shelf contract: reads / writes / check
    <slug>.md          notes
```

## Note format

One idea per note; kebab-case filename = the slug of the idea.

```markdown
---
title: Human title
description: one line, shown in search results
tags: comma, separated
updated: YYYY-MM-DD
source: where the content came from
---
# The first heading repeats the title

Body: markdown, relative links between notes.
```

Rules (from ICM, see [docs/ICM.md](ICM.md)):

- `AGENTS.md` routes and never holds content (keep it under ~60 lines).
- Frontmatter `title`/`description`/`tags`/`updated`/`source`; the first
  heading names the note (so `grep -rm1 '^# ' .` lists any tree).
- Links are relative and must resolve — `validate` checks them.
- `_index.md` is script-generated; never hand-edit it.
- Not-notes (`CONTEXT.md`, `_index.md`, `AGENTS.md`, README, LICENSE…) are
  structure, not knowledge; the loader skips them.
- No secrets, voice samples, or `.env` values in the bundle.

## Using it from Companion

`companion/knowledge.py` (stdlib-only) discovers notes and powers three
harness tools — `knowledge.search` (ranked: title×4, tags×3, description×2,
body), `knowledge.read` (sandboxed to the knowledge root), `knowledge.list` —
registered in the issue #3 tool registry, active as soon as the directory
exists. In `approval`/`auto` harness modes the model calls them; the llm
service injects a compact catalog into the tool chain. Point
`KNOWLEDGE_DIR` at any bundle (a shared network folder works — it's just
markdown).

## CLI

```
python -m companion.knowledge index          # regenerate _index.md
python -m companion.knowledge validate       # frontmatter + link check (exit 1 on issues)
python -m companion.knowledge search "..."   # ranked results; --json for machines
python -m companion.knowledge list --json    # full catalog
# add --dir PATH to target a bundle other than KNOWLEDGE_DIR
```

## Portability contract

A harness that wants to use a bundle needs only: read the `AGENTS.md`,
follow its routing table, read notes as markdown. A harness that wants to
maintain one needs: the frontmatter fields above and the ICM skill vendored
at [`skills/icm-architect/`](../skills/icm-architect) (its
`scripts/index.py`/`links.py` are drop-in for any bundle).
