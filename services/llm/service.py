"""LLM chat service.

Talks to any OpenAI API compatible endpoint: Ollama (``http://localhost:11434/v1``),
LM Studio (``http://localhost:1234/v1``), llama.cpp server, vLLM, OpenAI...
Keeps a rolling conversation in memory so the companion can hold a dialogue.

Endpoints:

- ``POST /chat``     ``{"message": "..."}`` -> ``{"reply": "..."}``
- ``GET  /history``  the in-memory conversation
- ``DELETE /history`` clear the conversation

Run from the repository root:

    python -m services.llm.service
"""
from __future__ import annotations

import logging
import threading
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from openai import OpenAI
from pydantic import BaseModel

from companion.config import get_settings
from companion.templates_init import compose_system_messages
from companion.knowledge import get_kb
from companion.tools import enabled_tools, tool_specs
from companion.tools import fs, knowledge as knowledge_tools, system_tools, web  # noqa: F401 — populate the tool registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.llm")

settings = get_settings()

client = OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key or "not-needed")
_history: list[dict] = []
_lock = threading.Lock()
# In-flight agentic chain (issue #3): system + history + user + tool turns.
_chain: list[dict] = []
_chain_user: str = ""

app = FastAPI(title="Companion LLM Service", version="0.2")


class ChatRequest(BaseModel):
    message: str


class ToolChatRequest(BaseModel):
    """One agentic round: send ``message`` to start, then ``tool_results``
    ([{"tool_call_id", "name", "result"}]) to continue until kind == "text"."""

    message: Optional[str] = None
    tool_results: Optional[list[dict]] = None


def _chat_sync(message: str) -> str:
    with _lock:
        _history.append({"role": "user", "content": message})
        messages = compose_system_messages(settings) + _history
        completion = client.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            timeout=settings.llm_timeout_seconds,
        )
        reply = (completion.choices[0].message.content or "").strip()
        _history.append({"role": "assistant", "content": reply})
        keep = max(settings.llm_history_max_turns, 0) * 2
        if keep and len(_history) > keep:
            del _history[: len(_history) - keep]
        return reply


@app.post("/chat")
async def chat(request: ChatRequest):
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Empty message.")
    try:
        reply = await run_in_threadpool(_chat_sync, message)
    except Exception as exc:  # noqa: BLE001 — surface endpoint failures as HTTP 502
        log.exception("LLM request failed")
        raise HTTPException(status_code=502, detail=f"Model endpoint error: {exc}") from exc
    log.info("Reply: %r", reply)
    return {"reply": reply}


def _knowledge_hint() -> Optional[dict]:
    """Compact catalog of the mounted knowledge base, for the tool chain
    (issue #5): the model sees the catalog and drills down via the tools."""
    kb = get_kb(settings)
    if kb is None:
        return None
    rows = kb.listing()
    if not rows:
        return None
    catalog = "; ".join(f"{row['path']}: {row['title']}" for row in rows[:40])[:1200]
    return {
        "role": "system",
        "content": (
            f"A shared knowledge base (ICM bundle) is mounted at {kb.root}. "
            f"Catalog: {catalog}. Answer from it with knowledge.search / "
            "knowledge.read when it is relevant."
        ),
    }


def _chat_tools_sync(message: Optional[str], tool_results: Optional[list]) -> dict:
    """One tool-capable LLM round. The orchestrator owns tool *execution*;
    this service owns the message chain and history."""
    global _chain, _chain_user
    with _lock:
        if tool_results is None:
            if not (message or "").strip():
                raise ValueError("Empty message.")
            _chain = (system := compose_system_messages(settings)) + list(_history) + [
                {"role": "user", "content": message.strip()}
            ]
            hint = _knowledge_hint()
            if hint:
                _chain.insert(len(system), hint)
            _chain_user = message.strip()
        else:
            if not _chain:
                raise ValueError("No agentic round in progress.")
            for item in tool_results:
                _chain.append({
                    "role": "tool",
                    "tool_call_id": str(item.get("tool_call_id", "")),
                    "content": str(item.get("result", "")),
                })
        completion = client.chat.completions.create(
            model=settings.llm_model,
            messages=_chain,
            tools=tool_specs(settings),
            tool_choice="auto",
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            timeout=settings.llm_timeout_seconds,
        )
        msg = completion.choices[0].message
        calls = list(msg.tool_calls or [])
        if calls:
            _chain.append({
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {"name": call.function.name, "arguments": call.function.arguments},
                    }
                    for call in calls
                ],
            })
            return {
                "kind": "tool_calls",
                "tool_calls": [
                    {"id": call.id, "name": call.function.name, "arguments": call.function.arguments}
                    for call in calls
                ],
            }
        reply = (msg.content or "").strip()
        _history.append({"role": "user", "content": _chain_user})
        _history.append({"role": "assistant", "content": reply})
        keep = max(settings.llm_history_max_turns, 0) * 2
        if keep and len(_history) > keep:
            del _history[: len(_history) - keep]
        _chain, _chain_user = [], ""
        return {"kind": "text", "reply": reply}


@app.post("/chat/tools")
async def chat_tools(request: ToolChatRequest):
    try:
        result = await run_in_threadpool(_chat_tools_sync, request.message, request.tool_results)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — surface endpoint failures as HTTP 502
        log.exception("LLM tool round failed")
        raise HTTPException(status_code=502, detail=f"Model endpoint error: {exc}") from exc
    if result["kind"] == "tool_calls":
        log.info("Tool calls: %s", ", ".join(c["name"] for c in result["tool_calls"]))
    return result


@app.get("/history")
def history():
    with _lock:
        return {"messages": list(_history)}


@app.delete("/history")
def clear_history():
    global _chain, _chain_user
    with _lock:
        _history.clear()
        _chain, _chain_user = [], ""
    return {"status": "cleared"}


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": settings.llm_model,
        "base_url": settings.llm_base_url,
        "history_turns": len(_history) // 2,
        "context_templates": settings.context_templates,
        "emotion_tag_style": settings.emotion_tag_style,
        "harness_mode": settings.harness_mode,
        "tools_enabled": [t.name for t in enabled_tools(settings)],
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.llm_service_host, port=settings.llm_service_port)
