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

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from openai import OpenAI
from pydantic import BaseModel

from companion.config import get_settings
from companion.templates_init import compose_system_messages

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.llm")

settings = get_settings()

client = OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key or "not-needed")
_history: list[dict] = []
_lock = threading.Lock()

app = FastAPI(title="Companion LLM Service", version="0.2")


class ChatRequest(BaseModel):
    message: str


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


@app.get("/history")
def history():
    with _lock:
        return {"messages": list(_history)}


@app.delete("/history")
def clear_history():
    with _lock:
        _history.clear()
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
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.llm_service_host, port=settings.llm_service_port)
