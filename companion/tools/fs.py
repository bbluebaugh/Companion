"""Sandboxed filesystem tools (issue #3): fs.read / fs.write / fs.list.

Every path is resolved and must land inside one of the ``TOOL_FS_ROOTS``
allowlist directories; anything else is refused. Writes are size-capped.
"""
from __future__ import annotations

from pathlib import Path

from companion.config import REPO_ROOT
from companion.tools import ToolDef, register

MAX_WRITE_BYTES = 64 * 1024
MAX_READ_CHARS = 2000


def _roots(settings) -> list[Path]:
    roots = []
    for raw in str(settings.tool_fs_roots).split(","):
        raw = raw.strip()
        if not raw:
            continue
        path = Path(raw).expanduser()
        roots.append((path if path.is_absolute() else REPO_ROOT / path).resolve())
    return roots


def resolve_under_roots(settings, path: str) -> Path:
    """Resolve ``path`` and enforce the TOOL_FS_ROOTS sandbox (else raises)."""
    roots = _roots(settings)
    if not roots:
        raise PermissionError("no TOOL_FS_ROOTS are configured")
    candidate = Path(str(path)).expanduser()
    if not candidate.is_absolute():
        candidate = roots[0] / candidate
    candidate = Path(str(candidate)).resolve()
    for root in roots:
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        return candidate
    raise PermissionError("path is outside the TOOL_FS_ROOTS sandbox")


def fs_read(settings, path: str = "", **_kw) -> dict:
    target = resolve_under_roots(settings, path)
    if not target.is_file():
        return {"ok": False, "error": f"not a file: {path}"}
    text = target.read_text(encoding="utf-8", errors="replace")
    truncated = len(text) > MAX_READ_CHARS
    return {"ok": True, "path": str(target), "content": text[:MAX_READ_CHARS], "truncated": truncated}


def fs_write(settings, path: str = "", content: str = "", append: bool = False, **_kw) -> dict:
    target = resolve_under_roots(settings, path)
    data = str(content).encode("utf-8")
    if len(data) > MAX_WRITE_BYTES:
        return {"ok": False, "error": f"content exceeds {MAX_WRITE_BYTES} bytes; write less"}
    if target.exists() and not target.is_file():
        return {"ok": False, "error": f"refusing to write over a directory: {path}"}
    if not target.parent.is_dir():
        return {"ok": False, "error": f"parent directory does not exist: {target.parent}"}
    with target.open("a" if append else "w", encoding="utf-8") as fh:
        fh.write(str(content))
    return {"ok": True, "path": str(target), "bytes": len(data), "append": bool(append)}


def fs_list(settings, path: str = "", **_kw) -> dict:
    target = resolve_under_roots(settings, path or ".")
    if not target.is_dir():
        return {"ok": False, "error": f"not a directory: {path}"}
    entries = []
    for child in sorted(target.iterdir()):
        entries.append({"name": child.name, "is_dir": child.is_dir(), "bytes": child.stat().st_size if child.is_file() else None})
        if len(entries) >= 200:
            break
    return {"ok": True, "path": str(target), "entries": entries}


register(ToolDef(
    name="fs.read",
    description="Read a text file inside the allowed workspace roots. Returns at most 2000 characters.",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string", "description": "File path (relative paths use the first allowed root)."}},
        "required": ["path"],
    },
    handler=fs_read,
    risk="low",
    summarize=lambda args: f"read the file {args.get('path', '?')}",
))

register(ToolDef(
    name="fs.write",
    description="Write (create/overwrite) a text file inside the allowed workspace roots. Set append=true to add to the end.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
            "append": {"type": "boolean", "description": "Append instead of overwrite (default false)."},
        },
        "required": ["path", "content"],
    },
    handler=fs_write,
    risk="high",
    summarize=lambda args: f"write {'to ' if args.get('append') else ''}the file {args.get('path', '?')}",
))

register(ToolDef(
    name="fs.list",
    description="List the files in a directory inside the allowed workspace roots.",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string", "description": "Directory path (default: the first allowed root)."}},
    },
    handler=fs_list,
    risk="low",
    summarize=lambda args: f"list the folder {args.get('path', '.')}",
))
