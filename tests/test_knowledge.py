"""Tests for the portable knowledge directory and its tools (issue #5)."""
from __future__ import annotations

import json

import pytest

from companion.config import REPO_ROOT, Settings
from companion.knowledge import KnowledgeBase, get_kb, knowledge_root, main, split_frontmatter
from companion.tools import execute_tool
from companion.tools import knowledge as knowledge_tools  # noqa: F401 — populate the registry

SKILL_DIR = REPO_ROOT / "skills" / "icm-architect"


@pytest.fixture()
def bundle(tmp_path):
    """A small, healthy knowledge bundle."""
    (tmp_path / "AGENTS.md").write_text(
        "# Test bundle\n\nRouting table.\n\n"
        "| Go to | Then |\n|---|---|\n| [overview](companion/overview.md) | stop |\n",
        encoding="utf-8",
    )
    shelf = tmp_path / "companion"
    shelf.mkdir()
    (shelf / "CONTEXT.md").write_text("# Contract\n\nreads / writes / check\n", encoding="utf-8")
    (shelf / "overview.md").write_text(
        "---\n"
        "title: Voice assistant overview\n"
        "description: What the voice assistant does.\n"
        "tags: voice, overview\n"
        "updated: 2026-12-13\n"
        "source: test\n"
        "---\n"
        "# Voice assistant overview\n\n"
        "The voice assistant listens and replies. See [setup](setup.md).\n",
        encoding="utf-8",
    )
    (shelf / "setup.md").write_text(
        "---\n"
        "title: Setup notes\n"
        "description: Install steps.\n"
        "tags: setup\n"
        "updated: 2026-12-01\n"
        "---\n"
        "# Setup notes\n\nInstall the voice pack first. voice voice voice voice voice voice\n",
        encoding="utf-8",
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Parsing + discovery
# ---------------------------------------------------------------------------

def test_split_frontmatter_present_and_absent():
    front, body = split_frontmatter("---\ntitle: X\n---\n# Body\n")
    assert "title: X" in front and body.strip().startswith("# Body")
    front, body = split_frontmatter("# No frontmatter\n")
    assert front == "" and body.startswith("# No")


def test_discovery_skips_structure(bundle):
    kb = KnowledgeBase(bundle)
    relpaths = {n.relpath for n in kb.notes()}
    assert relpaths == {"companion/overview.md", "companion/setup.md"}
    assert kb.entry().startswith("# Test bundle")


def test_note_fields_parsed(bundle):
    kb = KnowledgeBase(bundle)
    note = next(n for n in kb.notes() if n.relpath == "companion/overview.md")
    assert note.title == "Voice assistant overview"
    assert note.description == "What the voice assistant does."
    assert note.tags == ["voice", "overview"]
    assert note.updated == "2026-12-13"


def test_title_falls_back_to_first_heading(tmp_path):
    kb = KnowledgeBase(tmp_path)
    (tmp_path / "plain.md").write_text("# Heading Title\n\nbody\n", encoding="utf-8")
    assert kb.notes()[0].title == "Heading Title"


def test_hidden_and_underscore_folders_skipped(tmp_path):
    kb = KnowledgeBase(tmp_path)
    (tmp_path / "_drafts").mkdir()
    (tmp_path / "_drafts" / "note.md").write_text("# Draft\n", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "note.md").write_text("# Config\n", encoding="utf-8")
    assert kb.notes() == []


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def test_search_ranks_title_above_body(bundle):
    kb = KnowledgeBase(bundle)
    results = kb.search("voice")
    assert [r["path"] for r in results][0] == "companion/overview.md", "title+tags beat body hits"
    assert results[0]["score"] > results[1]["score"]


def test_search_empty_query_and_limit(bundle):
    kb = KnowledgeBase(bundle)
    assert kb.search("") == []
    assert kb.search("voice", limit=1).__len__() == 1


def test_search_snippet_falls_back_to_body(tmp_path):
    kb = KnowledgeBase(tmp_path)
    (tmp_path / "a.md").write_text("# A\n\n" + "x " * 300 + "needle here tail", encoding="utf-8")
    results = kb.search("needle")
    assert "needle" in results[0]["snippet"]


# ---------------------------------------------------------------------------
# Read + path safety
# ---------------------------------------------------------------------------

def test_read_note(bundle):
    kb = KnowledgeBase(bundle)
    out = kb.read("companion/overview.md")
    assert out["ok"] and "voice assistant" in out["content"]
    assert out["truncated"] is False


def test_read_truncates_long_note(bundle):
    kb = KnowledgeBase(bundle)
    (bundle / "companion" / "long.md").write_text("# Long\n\n" + "y" * 5000, encoding="utf-8")
    out = kb.read("companion/long.md")
    assert out["truncated"] is True and len(out["content"]) == 2000


escape_paths = ["../secret.md", "./../secret.md", "/etc/passwd"]
if REPO_ROOT.drive:  # Windows drive
    escape_paths.append("C:\\Windows\\win.ini")


@pytest.mark.parametrize("path", escape_paths)
def test_read_refuses_escapes(bundle, tmp_path, path):
    kb = KnowledgeBase(bundle)
    with pytest.raises((PermissionError, FileNotFoundError)):
        kb.read(path)


def test_read_missing_note(bundle):
    kb = KnowledgeBase(bundle)
    with pytest.raises(FileNotFoundError):
        kb.read("companion/nope.md")


# ---------------------------------------------------------------------------
# Index + validate
# ---------------------------------------------------------------------------

def test_build_index(bundle):
    kb = KnowledgeBase(bundle)
    index_path = kb.build_index()
    text = (bundle / "_index.md").read_text(encoding="utf-8")
    assert index_path.endswith("_index.md")
    assert "generated" in text
    assert "[Voice assistant overview](companion/overview.md)" in text
    assert "(voice, overview)" in text
    # _index.md is structure, not a note:
    assert "_index.md" not in {n.relpath for n in kb.notes()}


def test_validate_clean_bundle(bundle):
    assert KnowledgeBase(bundle).validate() == []


def test_validate_flags_problems(tmp_path):
    kb = KnowledgeBase(tmp_path)
    (tmp_path / "b.md").write_text("no frontmatter and no heading\n", encoding="utf-8")
    (tmp_path / "c.md").write_text(
        "# C\n\nSee [gone](missing.md) and [web](https://example.com/x.md).\n", encoding="utf-8"
    )
    issues = kb.validate()
    assert any("AGENTS.md" in i for i in issues)
    assert any("c.md: broken link -> missing.md" in i for i in issues)
    assert not any("example.com" in i for i in issues), "remote links are not checked"


# ---------------------------------------------------------------------------
# Settings integration + tools
# ---------------------------------------------------------------------------

def test_get_kb_absent_dir(tmp_path):
    settings = Settings(_env_file=None, knowledge_dir=str(tmp_path / "nope"))
    assert get_kb(settings) is None


def test_get_kb_cached(bundle):
    settings = Settings(_env_file=None, knowledge_dir=str(bundle))
    assert get_kb(settings) is get_kb(settings)
    assert knowledge_root(settings) == bundle.resolve()


def test_knowledge_tools_disabled_without_dir(tmp_path):
    from companion.tools import enabled_tools

    names = {t.name for t in enabled_tools(Settings(_env_file=None, knowledge_dir=str(tmp_path / "gone")))}
    assert not {"knowledge.search", "knowledge.read", "knowledge.list"} & names


def test_knowledge_tools_enabled_with_dir(bundle):
    from companion.tools import enabled_tools

    names = {t.name for t in enabled_tools(Settings(_env_file=None, knowledge_dir=str(bundle)))}
    assert {"knowledge.search", "knowledge.read", "knowledge.list"} <= names


def test_tool_search_end_to_end(bundle):
    settings = Settings(_env_file=None, knowledge_dir=str(bundle))
    result = execute_tool("knowledge.search", {"query": "voice"}, settings)
    payload = json.loads(result["result"])
    assert payload["ok"] and payload["results"][0]["title"] == "Voice assistant overview"


def test_tool_search_requires_query(bundle):
    settings = Settings(_env_file=None, knowledge_dir=str(bundle))
    result = execute_tool("knowledge.search", {}, settings)
    assert result["ok"] is False


def test_tool_read_and_escape(bundle):
    settings = Settings(_env_file=None, knowledge_dir=str(bundle))
    result = execute_tool("knowledge.read", {"path": "companion/setup.md"}, settings)
    payload = json.loads(result["result"])
    assert payload["ok"] and "Install" in payload["content"]
    escaped = execute_tool("knowledge.read", {"path": "../outside.md"}, settings)
    assert escaped["ok"] is False


def test_tool_list_includes_entry(bundle):
    settings = Settings(_env_file=None, knowledge_dir=str(bundle))
    payload = json.loads(execute_tool("knowledge.list", {}, settings)["result"])
    assert payload["ok"] and len(payload["notes"]) == 2
    assert payload["entry"].startswith("# Test bundle")


def test_tools_report_missing_dir_gracefully(tmp_path):
    settings = Settings(_env_file=None, knowledge_dir=str(tmp_path / "gone"))
    for name in ("knowledge.search", "knowledge.read", "knowledge.list"):
        # Through the registry: disabled tool, top-level error, never raises.
        result = execute_tool(name, {"query": "x", "path": "a.md"}, settings)
        assert result["ok"] is False and "result" not in result
        # Called directly: the handler names the setting to check.
        handler = {
            "knowledge.search": knowledge_tools.knowledge_search,
            "knowledge.read": knowledge_tools.knowledge_read,
            "knowledge.list": knowledge_tools.knowledge_list,
        }[name]
        payload = handler(settings, query="x", path="a.md")
        assert payload["ok"] is False and "KNOWLEDGE_DIR" in payload["error"]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_cli_index_and_validate_and_search(bundle, capsys):
    assert main(["index", "--dir", str(bundle)]) == 0
    assert (bundle / "_index.md").is_file()
    assert main(["validate", "--dir", str(bundle)]) == 0
    assert main(["list", "--dir", str(bundle)]) == 0
    capsys.readouterr()  # flush earlier output
    main(["search", "voice", "--dir", str(bundle), "--json"])
    printed = json.loads(capsys.readouterr().out)
    assert printed[0]["path"] == "companion/overview.md"


def test_cli_missing_dir_exits_1(tmp_path, capsys):
    assert main(["validate", "--dir", str(tmp_path / "gone")]) == 1


# ---------------------------------------------------------------------------
# Vendored skill integrity
# ---------------------------------------------------------------------------

def test_vendored_skill_integrity():
    for rel in ("SKILL.md", "LICENSE", "README.md", "VENDORED.md",
                "scripts/index.py", "scripts/links.py",
                "references/core.md", "assets/templates/entry.md"):
        assert (SKILL_DIR / rel).is_file(), f"missing vendored file: {rel}"
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---") and "name: icm-architect" in skill
    license_text = (SKILL_DIR / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    vendored = (SKILL_DIR / "VENDORED.md").read_text(encoding="utf-8")
    assert "RinDig/icm-architect" in vendored and "8bc2f56" in vendored


def test_shipped_knowledge_dir_validates():
    """The repo's own knowledge/ bundle must stay clean (dogfood)."""
    settings = Settings(_env_file=None, knowledge_dir=str(REPO_ROOT / "knowledge"))
    kb = get_kb(settings)
    assert kb is not None
    assert kb.notes(), "the shipped bundle should have notes"
    assert kb.validate() == []
