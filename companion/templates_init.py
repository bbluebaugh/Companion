"""Context template loading for the LLM service.

A *template* is a named markdown file in ``companion/templates/`` that is
injected into the chat as an extra system prompt, after ``LLM_SYSTEM_PROMPT``
and before the conversation history. Enable templates with a comma-separated
``CONTEXT_TEMPLATES`` setting (e.g. ``CONTEXT_TEMPLATES=emotion_v1``); an
empty value means no templates. Drop new ``.md`` files into the templates
directory to add your own.

Message composition order (stable, tested):

1. ``LLM_SYSTEM_PROMPT`` — the companion's persona.
2. Enabled templates, in the configured order.
3. The emotion format directive for ``EMOTION_TAG_STYLE`` (only when at least
   one template is enabled).
"""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger("companion.templates")

#: Directory holding the template markdown files.
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

#: Per-``emotion_tag_style`` instructions appended as a final system turn.
EMOTION_STYLE_DIRECTIVES = {
    "bracket": (
        "Format: begin every reply with a machine-readable emotion tag, "
        "e.g. [[emotion:happy]]. Use exactly one tag, one of: happy, excited, "
        "playful, amused, tender, soft, sad, wistful, calm, neutral. The tag "
        "is stripped before your reply is spoken, so never mention it in prose."
    ),
    "plain": (
        "Never use [[emotion:...]] tags; convey feeling only through word "
        "choice and punctuation."
    ),
    "off": (
        "Do not include [[emotion:...]] tags or any other metadata markup in "
        "your replies."
    ),
}


def list_templates() -> list[str]:
    """Names of all available templates (file stems, sorted)."""
    if not TEMPLATE_DIR.is_dir():
        return []
    return sorted(path.stem for path in TEMPLATE_DIR.glob("*.md"))


def enabled_template_names(raw: str) -> list[str]:
    """Parse the ``CONTEXT_TEMPLATES`` value into a list of names."""
    return [name.strip() for name in (raw or "").split(",") if name.strip()]


def load_template(name: str) -> str:
    """Read one template by name; raises ``FileNotFoundError`` if missing."""
    stem = Path(name).stem
    path = TEMPLATE_DIR / f"{stem}.md"
    if path.parent != TEMPLATE_DIR or not path.is_file():
        raise FileNotFoundError(f"Unknown context template {name!r} (looked in {TEMPLATE_DIR})")
    return path.read_text(encoding="utf-8").strip()


def compose_system_messages(settings) -> list[dict]:
    """Build the system-turn prefix for one chat request.

    Missing templates are logged and skipped so a typo in
    ``CONTEXT_TEMPLATES`` can never take the chat endpoint down.
    """
    messages: list[dict] = [{"role": "system", "content": settings.llm_system_prompt}]
    names = enabled_template_names(getattr(settings, "context_templates", ""))
    for name in names:
        try:
            messages.append({"role": "system", "content": load_template(name)})
        except FileNotFoundError:
            log.warning("Context template %r not found; skipping.", name)
    directive = EMOTION_STYLE_DIRECTIVES.get(getattr(settings, "emotion_tag_style", "off"))
    if names and directive:
        messages.append({"role": "system", "content": directive})
    return messages
