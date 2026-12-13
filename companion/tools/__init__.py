"""Machine-tool registry for the tool-using harness (issue #3).

Each tool is a name + JSON schema + handler + risk level. The orchestrator
runs the agentic loop; the LLM service advertises ``tool_specs()`` to the
model; approvals follow ``HARNESS_MODE`` + ``TOOL_MAX_RISK``.

Speech policy (issue #3 AC2): tool arguments and results are console-only —
never sent to TTS. Only humanized *summaries* (short, safe descriptions) are
spoken when asking permission.

Stdlib-only: this package imports cleanly in CI (no pyaudio/coqui).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

RISK_LEVELS = ("low", "medium", "high")
HARNESS_MODES = ("chat", "approval", "auto")

MAX_RESULT_CHARS = 2000  # tool results are truncated before the model sees them

Registry: Dict[str, "ToolDef"] = {}


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict
    handler: Callable[..., dict]
    risk: str = "low"
    enabled: Callable[[object], bool] = lambda settings: True
    summarize: Callable[[dict], str] = field(default=lambda args: "")

    def spec(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def register(tool: ToolDef) -> ToolDef:
    if tool.risk not in RISK_LEVELS:
        raise ValueError(f"unknown risk level {tool.risk!r} for tool {tool.name!r}")
    Registry[tool.name] = tool
    return tool


def enabled_tools(settings) -> List[ToolDef]:
    return [t for t in Registry.values() if t.enabled(settings)]


def tool_specs(settings) -> List[dict]:
    return [t.spec() for t in enabled_tools(settings)]


def risk_of(name: str) -> str:
    tool = Registry.get(str(name))
    return tool.risk if tool else "high"  # unknown tools are treated as high risk


def needs_approval(mode: str, risk: str, max_auto_risk: str) -> bool:
    """Approval floor: approval mode gates everything; auto mode gates only
    tools whose risk exceeds TOOL_MAX_RISK."""
    mode = str(mode).strip().lower()
    if mode == "approval":
        return True
    order = RISK_LEVELS
    risk_idx = order.index(risk) if risk in order else len(order) - 1
    max_idx = order.index(max_auto_risk) if max_auto_risk in order else 0
    return risk_idx > max_idx


def parse_arguments(raw) -> dict:
    """Tool arguments arrive as a JSON string (OpenAI wire format)."""
    if isinstance(raw, dict):
        return raw
    if raw in (None, ""):
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def execute_tool(name: str, arguments, settings) -> dict:
    """Run one tool call; never raises. Returns {"ok": bool, ...}."""
    tool = Registry.get(str(name))
    if tool is None:
        return {"ok": False, "error": f"unknown tool {name!r}"}
    if not tool.enabled(settings):
        return {"ok": False, "error": f"tool {name!r} is disabled by configuration"}
    args = parse_arguments(arguments)
    try:
        result = tool.handler(settings, **args)
    except TypeError as exc:  # bad/missing arguments from the model
        return {"ok": False, "error": f"bad arguments for {name}: {exc}"}
    except Exception as exc:  # noqa: BLE001 — tools must not crash the loop
        return {"ok": False, "error": f"{name} failed: {exc}"}
    payload = json.dumps(result, ensure_ascii=False, default=str)
    if len(payload) > MAX_RESULT_CHARS:
        payload = payload[:MAX_RESULT_CHARS] + "...(truncated)"
    return {"ok": bool(result.get("ok", True)), "result": payload}


def humanize_tool_calls(calls: List[dict], settings) -> str:
    """Short spoken-language summary of pending tool calls (safe to speak)."""
    parts = []
    for call in calls:
        tool = Registry.get(str(call.get("name")))
        args = parse_arguments(call.get("arguments"))
        if tool is None:
            parts.append(f"use an unknown tool ({call.get('name')})")
            continue
        text = tool.summarize(args) or f"run {tool.name}"
        parts.append(text)
    if not parts:
        return "do something"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + ", and " + parts[-1]
