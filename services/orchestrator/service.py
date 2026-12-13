"""Orchestrator service — the pipeline glue and speaker owner.

``POST /v1/utterance`` accepts raw WAV bytes (recorded by the wake-word
service) and runs the full pipeline:

    STT /transcribe  ->  LLM /chat (or /chat/tools agentic loop)  ->  TTS /synthesize  ->  speaker playback

With ``HARNESS_MODE=approval|auto`` the LLM may call machine tools
(``companion/tools``); only the final conversational text is ever spoken
(AC2). ``approval`` mode asks permission with a spoken yes/no via the
wake-word service ``POST /listen`` (typed y/n console fallback); ``auto``
mode runs low-risk tools immediately and asks only above ``TOOL_MAX_RISK``.

It returns ``{"status", "transcript", "reply", "played"}``. ``GET /health``
aggregates the health of every downstream service.

Run from the repository root:

    python -m services.orchestrator.service
"""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from companion import activity
from companion.audio_utils import play_wav_bytes
from companion.config import get_settings
from companion.tools import (
    enabled_tools,
    execute_tool,
    humanize_tool_calls,
    needs_approval,
    risk_of,
)
from companion.tools import fs, knowledge as knowledge_tools, system_tools, web  # noqa: F401 — populate the tool registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.orchestrator")

settings = get_settings()

_pipeline_lock = asyncio.Lock()
_client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _client
    _client = httpx.AsyncClient(timeout=settings.service_timeout_seconds)
    activity.start_from_settings(settings)
    yield
    activity.stop()
    await _client.aclose()


app = FastAPI(title="Companion Orchestrator", version="0.2", lifespan=lifespan)


def _require_client() -> httpx.AsyncClient:
    if _client is None:
        raise HTTPException(status_code=503, detail="Orchestrator is starting up")
    return _client


async def _transcript_of(wav_bytes: bytes) -> str | None:
    response = await _require_client().post(
        f"{settings.stt_url}/transcribe",
        content=wav_bytes,
        headers={"Content-Type": "audio/wav"},
    )
    if response.status_code >= 400:
        log.warning("STT service returned %s: %s", response.status_code, response.text)
        return None
    text = (response.json().get("text") or "").strip()
    return text or None


async def _reply_for(text: str) -> str:
    response = await _require_client().post(
        f"{settings.llm_service_url}/chat", json={"message": text}
    )
    response.raise_for_status()
    return response.json()["reply"]


async def _synthesized(text: str) -> bytes:
    response = await _require_client().post(f"{settings.tts_url}/synthesize", json={"text": text})
    response.raise_for_status()
    return response.content


async def _speak(text: str) -> None:
    wav_bytes = await _synthesized(text)
    await run_in_threadpool(play_wav_bytes, wav_bytes)


# ---------------------------------------------------------------------------
# Tool-using harness (issue #3)
# ---------------------------------------------------------------------------


async def _llm_tool_round(payload: dict) -> dict:
    response = await _require_client().post(
        f"{settings.llm_service_url}/chat/tools", json=payload
    )
    response.raise_for_status()
    return response.json()


async def _run_tool(call: dict) -> str:
    """Execute one tool call. Tool payloads are console-only (AC2)."""
    activity.set_state(f"tool:{call.get('name', '?')}")
    result = await run_in_threadpool(execute_tool, str(call.get("name")), call.get("arguments"), settings)
    log.info("Tool %s(%s) -> %s", call.get("name"), call.get("arguments"), (result.get("result") or "")[:300])
    return result.get("result") or json.dumps({"ok": False, "error": "no result"})


async def _request_approval(summary: str) -> str:
    """Spoken yes/no via the wake-word service; typed y/n console fallback."""
    spoken = f"I'd like to {summary}. Is that okay? Say yes or no."
    try:
        response = await _require_client().post(
            f"{settings.wake_word_url}/listen",
            json={"prompt_text": spoken, "timeout_seconds": settings.tool_approval_timeout_seconds},
            timeout=settings.tool_approval_timeout_seconds + 15,
        )
        answer = str(response.json().get("answer", "unavailable"))
    except Exception:  # noqa: BLE001 — wake-word outage falls back to the console
        answer = "unavailable"
    if answer in ("yes", "no", "timeout"):
        return answer
    log.info("Voice approval unavailable; asking on the console (y/n).")

    def _ask() -> str:
        try:
            return input(f"[approve] {summary} — type y to allow, anything else to deny: ").strip().lower()
        except (EOFError, OSError):
            return ""

    return "yes" if await run_in_threadpool(_ask) == "y" else "no"


async def _agentic_reply(text: str) -> str:
    """LLM reply, running tool rounds first when the harness is enabled.

    Speech policy: tool arguments and results NEVER reach TTS. Spoken output
    is limited to the final reply, auto-mode plan acknowledgments, and the
    humanized approval question (issue #3 AC2).
    """
    mode = settings.harness_mode
    if mode == "chat" or not enabled_tools(settings):
        return await _reply_for(text)

    activity.set_state("thinking")
    result = await _llm_tool_round({"message": text})
    acked = False
    for _round in range(settings.tool_max_rounds):
        if result.get("kind") != "tool_calls":
            break
        calls = result.get("tool_calls") or []
        results = []
        for call in calls:
            summary = humanize_tool_calls([call], settings)
            if needs_approval(mode, risk_of(str(call.get("name"))), settings.tool_max_risk):
                activity.set_state("speaking")
                answer = await _request_approval(summary)
                activity.set_state("thinking")
                if answer != "yes":
                    log.info("Tool %s denied (%s)", call.get("name"), answer)
                    results.append({
                        "tool_call_id": call.get("id", ""),
                        "name": call.get("name", ""),
                        "result": json.dumps({"ok": False, "denied": True, "reason": f"user {answer}"}),
                    })
                    continue
            elif not acked:
                acked = True
                try:
                    activity.set_state("speaking")
                    await _speak(f"On it: {humanize_tool_calls(calls, settings)}.")
                    activity.set_state("thinking")
                except Exception:  # noqa: BLE001 — plan ack is best-effort
                    log.debug("Auto-mode plan ack skipped (TTS unavailable)")
            out = await _run_tool(call)
            results.append({"tool_call_id": call.get("id", ""), "name": call.get("name", ""), "result": out})
        activity.set_state("thinking")
        result = await _llm_tool_round({"tool_results": results})
    if result.get("kind") == "text":
        return result.get("reply") or ""
    log.warning("Tool loop hit %d rounds without a final reply", settings.tool_max_rounds)
    return "I worked on that, but I didn't get a final answer."


@app.post("/v1/utterance")
async def utterance(request: Request):
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Empty request body; expected WAV bytes.")
    return await _process_utterance(body)


async def _process_utterance(body: bytes) -> dict:
    async with _pipeline_lock:
        transcript = None
        status = "ok"
        activity.set_state("thinking")
        try:
            transcript = await _transcript_of(body)
            if transcript is None:
                reply = settings.no_speech_reply
                status = "no-speech"
            else:
                log.info("Heard: %r", transcript)
                try:
                    reply = await _agentic_reply(transcript)
                except httpx.HTTPError:
                    log.exception("LLM service failure")
                    reply = settings.llm_error_reply
                    status = "llm-error"
        except httpx.HTTPError:
            log.exception("Pipeline failure")
            reply = settings.llm_error_reply
            status = "pipeline-error"

        played = False
        try:
            log.info("Assistant: %s", reply)
            activity.set_state("speaking")
            await _speak(reply)
            played = True
        except Exception:  # noqa: BLE001 — playback issues must not kill the service
            log.exception("TTS/playback failed; reply not spoken")
            status = "tts-failed" if status == "ok" else f"{status}+tts-failed"
        finally:
            activity.set_state("idle")

        return {"status": status, "transcript": transcript, "reply": reply, "played": played}


@app.get("/health")
async def health():
    services = {
        "wake_word": f"{settings.wake_word_url}/health",
        "stt": f"{settings.stt_url}/health",
        "llm": f"{settings.llm_service_url}/health",
        "tts": f"{settings.tts_url}/health",
    }

    async def check(name: str, url: str):
        try:
            response = await _require_client().get(url, timeout=5.0)
            return name, {"ok": response.status_code == 200, "detail": response.json()}
        except Exception as exc:  # noqa: BLE001
            return name, {"ok": False, "detail": str(exc)}

    checks = dict(await asyncio.gather(*(check(n, u) for n, u in services.items())))
    return {
        "status": "ok",
        "harness_mode": settings.harness_mode,
        "tools_enabled": [t.name for t in enabled_tools(settings)],
        "services": checks,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.orchestrator_host, port=settings.orchestrator_port)
