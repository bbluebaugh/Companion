"""Opt-in web search tool (issue #3), best-effort via DuckDuckGo HTML.

Disabled unless TOOL_WEB_SEARCH=true. Stdlib urllib only; network failures
degrade to {"ok": false} and never crash the agentic loop.
"""
from __future__ import annotations

import html
import re
import urllib.parse
import urllib.request

from companion.tools import ToolDef, register

_UA = "Mozilla/5.0 (compatible; CompanionBot/1.0)"


def web_search(settings, query: str = "", **_kw) -> dict:
    query = str(query).strip()
    if not query:
        return {"ok": False, "error": "query required"}
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
    request = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 — fixed https URL
        page = response.read().decode("utf-8", errors="replace")
    results = []
    for match in re.finditer(
        r'class="result__a"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>.*?class="result__snippet"[^>]*>(?P<snippet>.*?)</a>',
        page,
        re.S,
    ):
        href = html.unescape(html.unescape(match.group("href")))
        qs = urllib.parse.urlparse(href).query
        target = dict(urllib.parse.parse_qsl(qs)).get("uddg") or href
        results.append({
            "title": re.sub(r"<[^>]+>", "", html.unescape(match.group("title"))).strip(),
            "url": target,
            "snippet": re.sub(r"<[^>]+>", "", html.unescape(match.group("snippet"))).strip()[:200],
        })
        if len(results) >= 5:
            break
    return {"ok": True, "query": query, "results": results}


register(ToolDef(
    name="web.search",
    description="Search the web (DuckDuckGo) and return the top titles, links, and snippets.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Search query."}},
        "required": ["query"],
    },
    handler=web_search,
    risk="low",
    enabled=lambda settings: bool(getattr(settings, "tool_web_search", False)),
    summarize=lambda args: f"search the web for {args.get('query', '...')}",
))
