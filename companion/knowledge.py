"""Portable knowledge directory loader (issue #5).

The knowledge directory is an ICM *knowledge bundle*: plain folders and
markdown with YAML-ish frontmatter, entered through ``AGENTS.md`` and
described in ``docs/KNOWLEDGE_DIR.md``. Nothing in this module depends on a
Companion runtime — the same folder works for any agent harness (issue #5,
AC2), and the vendored ``skills/icm-architect`` scripts operate on it too.

Note format (per note .md file):

    ---
    title: Human title
    description: one-line summary
    tags: a, b, c
    updated: 2026-12-13
    source: where it came from
    ---
    # First heading repeats the title
    ...body...

Standard library only, safe to import in CI.
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from companion.config import REPO_ROOT

MAX_NOTE_CHARS = 2000
SEARCH_SNIPPET_CHARS = 200

# Files that are structure, not knowledge notes (mirrors upstream index.py).
NOT_NOTES = {
    "_index.md", "index.md", "log.md", "context.md", "agents.md",
    "claude.md", "gemini.md", "readme.md", "license", "vendored.md",
}


def split_frontmatter(text: str) -> tuple[str, str]:
    """Return ``(frontmatter, body)``; frontmatter is "" when absent."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[3:end], text[end + 4:]
    return "", text


def frontmatter_field(front: str, name: str) -> str:
    match = re.search(rf"^{name}:\s*(.+)$", front, re.M)
    if not match:
        return ""
    value = match.group(1).strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return re.split(r"\s+#", value, maxsplit=1)[0]  # drop a trailing YAML comment


@dataclass
class Note:
    path: Path
    relpath: str
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    updated: str = ""
    source: str = ""
    body: str = ""

    def haystack(self) -> str:
        return " ".join([self.title, self.description, " ".join(self.tags), self.body]).lower()


class KnowledgeBase:
    """Discovers, searches and validates the notes under one root folder."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    # -- discovery ---------------------------------------------------------

    def _is_note(self, path: Path) -> bool:
        rel = path.relative_to(self.root)
        if path.name.lower() in NOT_NOTES:
            return False
        return not any(part.startswith((".", "_")) for part in rel.parts)

    def notes(self) -> list[Note]:
        found = []
        for path in sorted(self.root.rglob("*.md")):
            if not path.is_file() or not self._is_note(path):
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            front, body = split_frontmatter(text)
            heading = re.search(r"^# (.+)$", body, re.M)
            tags_raw = frontmatter_field(front, "tags")
            found.append(
                Note(
                    path=path,
                    relpath=path.relative_to(self.root).as_posix(),
                    title=frontmatter_field(front, "title")
                    or (heading.group(1).strip() if heading else path.stem),
                    description=frontmatter_field(front, "description"),
                    tags=[t.strip() for t in tags_raw.split(",") if t.strip()],
                    updated=frontmatter_field(front, "updated"),
                    source=frontmatter_field(front, "source"),
                    body=body,
                )
            )
        return found

    def entry(self) -> str:
        """The AGENTS.md entry file ("" when absent)."""
        for name in ("AGENTS.md", "agents.md"):
            entry = self.root / name
            if entry.is_file():
                return entry.read_text(encoding="utf-8", errors="replace")
        return ""

    # -- access ------------------------------------------------------------

    def resolve_note(self, relpath: str) -> Path:
        """Resolve a note path; refuse anything escaping the knowledge root."""
        candidate = Path(str(relpath)).expanduser()
        candidate = (candidate if candidate.is_absolute() else self.root / candidate).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError:
            raise PermissionError("path is outside the knowledge directory")
        if not candidate.is_file():
            raise FileNotFoundError(f"no such knowledge note: {relpath}")
        return candidate

    def read(self, relpath: str) -> dict:
        target = self.resolve_note(relpath)
        text = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(text) > MAX_NOTE_CHARS
        return {
            "ok": True,
            "path": relpath,
            "content": text[:MAX_NOTE_CHARS],
            "truncated": truncated,
        }

    def search(self, query: str, limit: int = 5) -> list[dict]:
        tokens = [t for t in re.findall(r"\w+", str(query).lower()) if len(t) >= 2]
        scored = []
        for note in self.notes():
            if not tokens:
                continue
            score = 0
            title = note.title.lower()
            desc = note.description.lower()
            tags = " ".join(note.tags).lower()
            body = note.body.lower()
            for token in tokens:
                score += 4 * title.count(token)
                score += 3 * tags.count(token)
                score += 2 * desc.count(token)
                score += min(body.count(token), 5)
            if score > 0:
                scored.append((score, note))
        scored.sort(key=lambda pair: (-pair[0], pair[1].relpath))
        results = []
        for score, note in scored[: max(1, int(limit))]:
            snippet = note.description
            if not snippet:
                lowered = note.body.lower()
                at = lowered.find(tokens[0] if tokens else "")
                start = max(0, at - SEARCH_SNIPPET_CHARS // 2) if at >= 0 else 0
                snippet = re.sub(r"\s+", " ", note.body[start:start + SEARCH_SNIPPET_CHARS]).strip()
            results.append(
                {"path": note.relpath, "title": note.title, "tags": note.tags,
                 "updated": note.updated, "score": score, "snippet": snippet}
            )
        return results

    def listing(self) -> list[dict]:
        return [
            {"path": n.relpath, "title": n.title, "tags": n.tags, "updated": n.updated,
             "description": n.description}
            for n in self.notes()
        ]

    # -- maintenance -------------------------------------------------------

    def build_index(self) -> str:
        """Write ``_index.md`` at the root (generated; never hand-edited)."""
        lines = [
            "<!-- generated by `python -m companion.knowledge index`; do not edit -->",
            "# Knowledge index",
            "",
            f"Entry file: [AGENTS.md](AGENTS.md) — {len(self.notes())} notes.",
            "",
        ]
        for note in self.notes():
            import urllib.parse
            link = urllib.parse.quote(note.relpath)
            line = f"- [{note.title}]({link})"
            if note.description:
                line += f" - {note.description}"
            if note.tags:
                line += f" ({', '.join(note.tags)})"
            lines.append(line)
        index = self.root / "_index.md"
        index.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return str(index)

    def validate(self) -> list[str]:
        """Return human-readable problems (empty list = healthy)."""
        issues = []
        if not self.entry():
            issues.append("missing AGENTS.md entry file")
        notes = self.notes()
        for note in notes:
            if not note.description:
                issues.append(f"{note.relpath}: no description in frontmatter")
            for match in re.finditer(r"\]\(([^)\s#]+\.md)(?:#[^)]*)?\)", note.body):
                target = match.group(1)
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("/"):
                    continue
                if not (note.path.parent / target).resolve().is_file():
                    issues.append(f"{note.relpath}: broken link -> {target}")
        return issues


# ---------------------------------------------------------------------------
# Settings integration (shared by the tools and the LLM prompt)
# ---------------------------------------------------------------------------

_CACHE: dict[str, KnowledgeBase] = {}


def knowledge_root(settings) -> Path:
    raw = Path(str(settings.knowledge_dir)).expanduser()
    return (raw if raw.is_absolute() else REPO_ROOT / raw).resolve()


def get_kb(settings) -> KnowledgeBase | None:
    """The mounted knowledge base, or None when the directory is absent."""
    root = knowledge_root(settings)
    if not root.is_dir():
        return None
    kb = _CACHE.get(str(root))
    if kb is None:
        kb = KnowledgeBase(root)
        _CACHE[str(root)] = kb
    return kb


# ---------------------------------------------------------------------------
# CLI: python -m companion.knowledge index|validate|search|list
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="companion.knowledge", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["index", "validate", "search", "list"])
    parser.add_argument("argument", nargs="?", default="")
    parser.add_argument("--dir", default="", help="knowledge dir override (default: KNOWLEDGE_DIR)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    from companion.config import get_settings

    settings = get_settings()
    if args.dir:
        settings = settings.model_copy(update={"knowledge_dir": args.dir})
    kb = get_kb(settings)
    if kb is None:
        print(f"knowledge directory not found: {knowledge_root(settings)}")
        return 1

    if args.command == "index":
        print(f"wrote {kb.build_index()}")
        return 0
    if args.command == "validate":
        issues = kb.validate()
        for issue in issues:
            print(f"  - {issue}")
        print(f"{len(kb.notes())} notes, {len(issues)} issues")
        return 1 if issues else 0
    if args.command == "list":
        rows = kb.listing()
        print(json.dumps(rows, indent=2) if args.json else "\n".join(
            f"{r['path']}  [{', '.join(r['tags'])}]  {r['title']}" for r in rows
        ))
        return 0
    # search
    results = kb.search(args.argument)
    print(json.dumps(results, indent=2) if args.json else "\n".join(
        f"{r['path']}  ({r['score']})  {r['title']} — {r['snippet'][:120]}" for r in results
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
