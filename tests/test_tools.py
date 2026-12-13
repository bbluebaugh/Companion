"""Tests for the machine-tool registry and approvals (issue #3)."""
from __future__ import annotations

import json
import os
import sys

import pytest
from pydantic import ValidationError

from companion.config import Settings
from companion.tools import (
    MAX_RESULT_CHARS,
    Registry,
    enabled_tools,
    execute_tool,
    humanize_tool_calls,
    needs_approval,
    parse_arguments,
    risk_of,
    tool_specs,
)
from companion.tools import fs, knowledge, system_tools, web  # noqa: F401 — populate the registry
from companion.tools.approval import parse_approval


@pytest.fixture
def sandbox(tmp_path):
    return Settings(_env_file=None, tool_fs_roots=str(tmp_path))


# ---------------------------------------------------------------------------
# Registry + specs
# ---------------------------------------------------------------------------

def test_registry_contains_all_tools():
    assert set(Registry) == {
        "fs.read", "fs.write", "fs.list",
        "system.info", "app.launch", "web.search",
        "knowledge.search", "knowledge.read", "knowledge.list",
    }


def test_specs_are_openai_function_shapes():
    specs = tool_specs(Settings(_env_file=None))
    assert specs, "expected at least the fs + system tools"
    for spec in specs:
        assert spec["type"] == "function"
        function = spec["function"]
        assert function["name"] and function["description"]
        assert function["parameters"]["type"] == "object"


def test_default_enablement_flags():
    names = {t.name for t in enabled_tools(Settings(_env_file=None))}
    assert {"fs.read", "fs.write", "fs.list", "system.info"} <= names
    assert "app.launch" not in names, "app.launch must be off with an empty allowlist"
    assert "web.search" not in names, "web.search is opt-in"


def test_opt_in_flags():
    settings = Settings(
        _env_file=None, tool_app_allowlist="notepad", tool_web_search=True
    )
    names = {t.name for t in enabled_tools(settings)}
    assert {"app.launch", "web.search"} <= names


def test_risk_levels():
    assert risk_of("fs.read") == "low"
    assert risk_of("fs.write") == "high"
    assert risk_of("app.launch") == "medium"
    assert risk_of("does.not.exist") == "high", "unknown tools are treated as high risk"


@pytest.mark.parametrize(
    "mode, risk, max_risk, expected",
    [
        ("approval", "low", "high", True),
        ("approval", "high", "low", True),
        ("auto", "low", "medium", False),
        ("auto", "medium", "medium", False),
        ("auto", "high", "medium", True),
        ("auto", "high", "high", False),
        ("auto", "medium", "low", True),
    ],
)
def test_needs_approval_matrix(mode, risk, max_risk, expected):
    assert needs_approval(mode, risk, max_risk) is expected


def test_parse_arguments():
    assert parse_arguments('{"a": 1}') == {"a": 1}
    assert parse_arguments({"a": 1}) == {"a": 1}
    assert parse_arguments(None) == {}
    assert parse_arguments("not json") == {}
    assert parse_arguments("[1, 2]") == {}, "non-object JSON is ignored"


# ---------------------------------------------------------------------------
# Filesystem sandbox
# ---------------------------------------------------------------------------

def test_fs_write_read_list_roundtrip(sandbox, tmp_path):
    write = execute_tool("fs.write", {"path": "notes.txt", "content": "hello"}, sandbox)
    assert write["ok"] is True
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "hello"

    read = execute_tool("fs.read", json.dumps({"path": "notes.txt"}), sandbox)
    assert read["ok"] is True
    assert "hello" in json.loads(read["result"])["content"]

    listing = execute_tool("fs.list", {}, sandbox)
    assert listing["ok"] is True
    assert any(e["name"] == "notes.txt" for e in json.loads(listing["result"])["entries"])


def test_fs_write_append(sandbox, tmp_path):
    execute_tool("fs.write", {"path": "a.txt", "content": "one"}, sandbox)
    execute_tool("fs.write", {"path": "a.txt", "content": " two", "append": True}, sandbox)
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "one two"


# Backslash escapes only mean something on Windows; on POSIX they are
# ordinary filename characters that stay inside the sandbox.
ESCAPE_PATHS = ["../outside.txt", "/etc/passwd"]
if os.name == "nt":
    ESCAPE_PATHS.append("..\\..\\Windows\\win.ini")


@pytest.mark.parametrize("path", ESCAPE_PATHS)
def test_fs_sandbox_rejects_escapes(sandbox, path):
    result = execute_tool("fs.read", {"path": path}, sandbox)
    assert result["ok"] is False
    assert "outside" in result["error"]


def test_fs_sandbox_blocks_sibling_directory(tmp_path, sandbox):
    sibling = tmp_path.parent / (tmp_path.name + "-sibling")
    sibling.mkdir(exist_ok=True)
    (sibling / "secret.txt").write_text("secret", encoding="utf-8")
    result = execute_tool("fs.read", {"path": str(sibling / "secret.txt")}, sandbox)
    assert result["ok"] is False


def test_fs_write_size_cap(sandbox):
    result = execute_tool("fs.write", {"path": "big.txt", "content": "x" * (64 * 1024 + 1)}, sandbox)
    assert result["ok"] is False
    assert "exceeds" in json.loads(result["result"])["error"]


def test_execute_tool_unknown_and_bad_args(sandbox):
    assert execute_tool("nope.nope", {}, sandbox)["ok"] is False
    bad = execute_tool("fs.read", {}, sandbox)  # path required, default "" -> not a file
    assert bad["ok"] is False


def test_execute_tool_truncates_long_results(sandbox, tmp_path):
    (tmp_path / "long.txt").write_text("y" * 5000, encoding="utf-8")
    result = execute_tool("fs.read", {"path": "long.txt"}, sandbox)
    assert result["ok"] is True
    assert result["result"].endswith("...(truncated)")
    assert len(result["result"]) <= MAX_RESULT_CHARS + len("...(truncated)")


def test_app_launch_rejects_non_allowlisted(sandbox):
    settings = Settings(_env_file=None, tool_app_allowlist="mystery-binary")
    result = execute_tool("app.launch", {"name": "calc"}, settings)
    assert result["ok"] is False
    assert "TOOL_APP_ALLOWLIST" in json.loads(result["result"])["error"]


def test_app_launch_allowlisted_executable(sandbox):
    name = os.path.basename(sys.executable).lower()
    settings = Settings(_env_file=None, tool_app_allowlist=name)
    result = execute_tool("app.launch", {"name": sys.executable, "args": ["-c", "pass"]}, settings)
    assert result["ok"] is True
    assert json.loads(result["result"])["pid"] > 0


def test_system_info(sandbox):
    result = execute_tool("system.info", {}, sandbox)
    assert result["ok"] is True
    payload = json.loads(result["result"])
    assert payload["platform"] and payload["cpu_count"]


# ---------------------------------------------------------------------------
# web.search (offline: fake the HTTP layer)
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, page: bytes):
        self._page = page

    def read(self):
        return self._page

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_web_search_parses_results(monkeypatch):
    page = (
        '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa">'
        "Title &amp; One</a> filler "
        '<a class="result__snippet" href="#">Hello <b>world</b></a>'
    ).encode("utf-8")
    monkeypatch.setattr(web.urllib.request, "urlopen", lambda *a, **k: _FakeResponse(page))
    result = web.web_search(Settings(_env_file=None, tool_web_search=True), query="hello")
    assert result["ok"] is True
    assert result["results"][0]["url"] == "https://example.com/a"
    assert result["results"][0]["title"] == "Title & One"
    assert "world" in result["results"][0]["snippet"]


def test_web_search_requires_query(monkeypatch):
    assert web.web_search(Settings(_env_file=None), query="  ")["ok"] is False


# ---------------------------------------------------------------------------
# Spoken approvals + humanization
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        ("Yes.", "yes"), ("yeah", "yes"), ("YEP!", "yes"), ("OK", "yes"),
        ("do it", "yes"), ("go ahead", "yes"), ("proceed", "yes"),
        ("no", "no"), ("Nope!", "no"), ("Stop", "no"), ("no thanks", "no"),
        ("abort", "no"), ("maybe", None), ("um", None), ("", None), (None, None),
    ],
)
def test_parse_approval_matrix(text, expected):
    assert parse_approval(text) == expected


def test_humanize_tool_calls():
    settings = Settings(_env_file=None)
    one = humanize_tool_calls([{"name": "fs.read", "arguments": '{"path": "notes.txt"}'}], settings)
    assert one == "read the file notes.txt"
    many = humanize_tool_calls(
        [
            {"name": "fs.read", "arguments": '{"path": "a.txt"}'},
            {"name": "fs.write", "arguments": '{"path": "b.txt", "content": "x"}'},
        ],
        settings,
    )
    assert many == "read the file a.txt, and write the file b.txt"
    assert "unknown" in humanize_tool_calls([{"name": "nope.nope"}], settings)


# ---------------------------------------------------------------------------
# Settings validation
# ---------------------------------------------------------------------------

def test_harness_defaults():
    settings = Settings(_env_file=None)
    assert settings.harness_mode == "chat"
    assert settings.tool_max_risk == "medium"
    assert settings.tool_max_rounds == 8
    assert settings.tool_web_search is False


def test_harness_mode_normalized_and_validated():
    assert Settings(_env_file=None, harness_mode=" AUTO ").harness_mode == "auto"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, harness_mode="approved")


def test_tool_settings_validated():
    assert Settings(_env_file=None, tool_max_risk="High").tool_max_risk == "high"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, tool_max_risk="extreme")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, tool_max_rounds=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, tool_max_rounds=21)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, tool_approval_timeout_seconds=2)
