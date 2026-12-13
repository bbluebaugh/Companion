---
title: ICM — Interpretable Context Methodology
description: Folder structure as agent architecture; the skill Companion vendors.
tags: icm, method, knowledge-bundle
updated: 2026-12-13
source: skills/icm-architect (RinDig/icm-architect, MIT, arXiv:2603.16021)
---
# ICM — Interpretable Context Methodology

ICM makes the folder structure the agent architecture: numbered folders carry
sequence, hierarchy carries context scope, plain markdown carries state, and
small routing files (`AGENTS.md` → catalogs → shelves) replace a multi-agent
framework. A person can open any folder and see the system's state.

Ten invariants (short form): one folder one job; a small stable entry file;
numbering encodes order; every working folder has a `CONTEXT.md` contract;
factory (references) apart from product (outputs); every step ends at a
check; load only what the step needs; plain markdown + frontmatter + links;
status lives on disk (indexes are generated); instantiate by copying
templates.

Companion vendors the full architect skill at `skills/icm-architect/`
(standard Agent Skills format, works in any harness) and runs this very
directory as an ICM knowledge bundle. Assessment and integration notes:
`docs/ICM.md`.
