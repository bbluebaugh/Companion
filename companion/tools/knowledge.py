"""Knowledge-base tools (issue #5): search / read / list.

All three read the portable knowledge directory (``KNOWLEDGE_DIR``) through
``companion.knowledge`` — the same plain-markdown ICM bundle any harness can
mount. Risk: low (read-only, sandboxed to the knowledge root).
"""
from __future__ import annotations

from companion.knowledge import get_kb
from companion.tools import ToolDef, register

_NO_KB = "knowledge directory not found (check KNOWLEDGE_DIR)"


def knowledge_search(settings, query: str = "", limit: int = 5, **_kw) -> dict:
    kb = get_kb(settings)
    if kb is None:
        return {"ok": False, "error": _NO_KB}
    if not str(query).strip():
        return {"ok": False, "error": "query required"}
    return {"ok": True, "query": query, "results": kb.search(query, limit=int(limit))}


def knowledge_read(settings, path: str = "", **_kw) -> dict:
    kb = get_kb(settings)
    if kb is None:
        return {"ok": False, "error": _NO_KB}
    try:
        return kb.read(path)
    except (PermissionError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}


def knowledge_list(settings, **_kw) -> dict:
    kb = get_kb(settings)
    if kb is None:
        return {"ok": False, "error": _NO_KB}
    return {"ok": True, "root": str(kb.root), "notes": kb.listing(), "entry": kb.entry()[:1500]}


register(ToolDef(
    name="knowledge.search",
    description="Search the shared knowledge base for notes relevant to a question. Returns ranked titles, tags and snippets.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "description": "Max results (default 5)."}},
        "required": ["query"],
    },
    handler=knowledge_search,
    risk="low",
    enabled=lambda settings: get_kb(settings) is not None,
    summarize=lambda args: f"search the knowledge base for {args.get('query', '?')}",
))

register(ToolDef(
    name="knowledge.read",
    description="Read one knowledge note by its path (as returned by knowledge.search or knowledge.list).",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string", "description": "Note path relative to the knowledge root, e.g. 'companion/setup.md'."}},
        "required": ["path"],
    },
    handler=knowledge_read,
    risk="low",
    enabled=lambda settings: get_kb(settings) is not None,
    summarize=lambda args: f"read the knowledge note {args.get('path', '?')}",
))

register(ToolDef(
    name="knowledge.list",
    description="List every note in the shared knowledge base with titles and tags, plus the entry-file text.",
    parameters={"type": "object", "properties": {}},
    handler=knowledge_list,
    risk="low",
    enabled=lambda settings: get_kb(settings) is not None,
    summarize=lambda args: "list the knowledge base",
))
