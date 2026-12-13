"""Agentic-loop mechanics tests for the orchestrator harness (issue #3).

No network, no microphone: the LLM round, tool execution, approvals, TTS
playback, and STT are replaced with fakes; we assert on what would be
spoken, what would be executed, and what the model gets fed back.
"""
from __future__ import annotations

import asyncio
import json
from collections import deque

import pytest

from companion import activity
from companion.config import Settings
import services.orchestrator.service as orch

_REAL_RUN_TOOL = orch._run_tool  # the real executor, before any fakes are applied


class Harness:
    def __init__(self, monkeypatch, tmp_path, **overrides):
        kwargs = dict(
            harness_mode="auto",
            tool_fs_roots=str(tmp_path),
            tool_max_risk="medium",
            tool_max_rounds=4,
        )
        kwargs.update(overrides)
        settings = Settings(_env_file=None, **kwargs)
        monkeypatch.setattr(orch, "settings", settings)
        monkeypatch.setattr(orch, "_pipeline_lock", asyncio.Lock())
        self.settings = settings
        self.spoken: list[str] = []
        self.executed: list[dict] = []
        self.approvals: list[str] = []
        self.states: list[str] = []
        self.llm_payloads: list[dict] = []
        self.llm_rounds: deque = deque()
        self.approval_answers: deque = deque()
        self.chat_calls: list[str] = []

        async def fake_speak(text):
            self.spoken.append(text)

        async def fake_llm_round(payload):
            self.llm_payloads.append(payload)
            return self.llm_rounds.popleft()

        async def fake_run_tool(call):
            self.executed.append(call)
            return json.dumps({"ok": True, "note": "SECRET-RESULT"})

        async def fake_approval(summary):
            self.approvals.append(summary)
            return self.approval_answers.popleft() if self.approval_answers else "yes"

        async def fake_reply_for(text):
            self.chat_calls.append(text)
            return "plain-chat-reply"

        async def fake_transcript(wav):
            return "the transcript"

        def fake_state(state):
            self.states.append(state)

        monkeypatch.setattr(orch, "_speak", fake_speak)
        monkeypatch.setattr(orch, "_llm_tool_round", fake_llm_round)
        monkeypatch.setattr(orch, "_run_tool", fake_run_tool)
        monkeypatch.setattr(orch, "_request_approval", fake_approval)
        monkeypatch.setattr(orch, "_reply_for", fake_reply_for)
        monkeypatch.setattr(orch, "_transcript_of", fake_transcript)
        monkeypatch.setattr(activity, "set_state", fake_state)

    def tool_call_round(self, name="fs.read", arguments='{"path": "notes.txt"}'):
        self.llm_rounds.append(
            {"kind": "tool_calls", "tool_calls": [{"id": "call_1", "name": name, "arguments": arguments}]}
        )

    def text_round(self, reply="final answer"):
        self.llm_rounds.append({"kind": "text", "reply": reply})


def tool_results_from(payloads, index=1):
    return payloads[index]["tool_results"]


# ---------------------------------------------------------------------------


def test_chat_mode_uses_plain_chat(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path, harness_mode="chat")
    result = asyncio.run(orch._process_utterance(b"wav-bytes"))
    assert result["reply"] == "plain-chat-reply"
    assert harness.chat_calls == ["the transcript"]
    assert harness.llm_payloads == [], "no tool rounds in chat mode"
    assert harness.spoken == ["plain-chat-reply"]
    assert result["status"] == "ok" and result["played"] is True


def test_auto_mode_executes_then_speaks_only_conversational_text(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path)
    harness.tool_call_round()
    harness.text_round("done for you")
    reply = asyncio.run(orch._agentic_reply("read my notes"))

    assert reply == "done for you"
    assert [c["name"] for c in harness.executed] == ["fs.read"]
    fed = tool_results_from(harness.llm_payloads)
    assert fed[0]["tool_call_id"] == "call_1" and "SECRET-RESULT" in fed[0]["result"]
    # Mid-loop speech is only the plan ack; the final reply is spoken by the
    # pipeline, and tool payloads are never spoken at all (AC2).
    assert harness.spoken == ["On it: read the file notes.txt."]
    assert not any("SECRET-RESULT" in text for text in harness.spoken)
    assert harness.approvals == [], "auto mode skips approval under TOOL_MAX_RISK"


def test_pipeline_speaks_only_plan_ack_and_final_reply(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path)
    harness.tool_call_round()
    harness.text_round("done for you")
    result = asyncio.run(orch._process_utterance(b"wav-bytes"))
    assert result["reply"] == "done for you" and result["played"] is True
    assert harness.spoken == ["On it: read the file notes.txt.", "done for you"]


def test_approval_mode_denial_feeds_model_and_skips_execution(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path, harness_mode="approval")
    harness.approval_answers.append("no")
    harness.tool_call_round(name="fs.write", arguments='{"path": "notes.txt", "content": "x"}')
    harness.text_round("okay, skipping that")
    reply = asyncio.run(orch._agentic_reply("rewrite my notes"))

    assert reply == "okay, skipping that"
    assert harness.approvals == ["write the file notes.txt"]
    assert harness.executed == [], "denied tools must not run (AC3)"
    fed = tool_results_from(harness.llm_payloads)
    assert json.loads(fed[0]["result"])["denied"] is True
    assert harness.spoken == [], "approval mode speaks nothing mid-loop (AC2)"


def test_approval_mode_yes_executes(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path, harness_mode="approval")
    harness.approval_answers.append("yes")
    harness.tool_call_round()
    harness.text_round("here it is")
    asyncio.run(orch._agentic_reply("read my notes"))
    assert [c["name"] for c in harness.executed] == ["fs.read"]
    assert json.loads(tool_results_from(harness.llm_payloads)[0]["result"])["ok"] is True


def test_approval_timeout_denies(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path, harness_mode="approval")
    harness.approval_answers.append("timeout")
    harness.tool_call_round(name="fs.write")
    harness.text_round("cancelling")
    asyncio.run(orch._agentic_reply("overwrite everything"))
    assert harness.executed == [], "a timeout is a denial"
    assert json.loads(tool_results_from(harness.llm_payloads)[0]["result"])["reason"] == "user timeout"


def test_auto_mode_high_risk_still_asks(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path)  # max risk = medium; fs.write = high
    harness.approval_answers.append("no")
    harness.tool_call_round(name="fs.write", arguments='{"path": "x.txt", "content": "boom"}')
    harness.text_round("not doing that")
    asyncio.run(orch._agentic_reply("write over my files"))
    assert harness.approvals == ["write the file x.txt"]
    assert harness.executed == []


def test_plan_ack_spoken_once_per_utterance(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path)
    harness.tool_call_round()
    harness.tool_call_round()  # second round also auto-approved
    harness.text_round("all set")
    asyncio.run(orch._agentic_reply("two reads"))
    acks = [text for text in harness.spoken if text.startswith("On it:")]
    assert len(acks) == 1


def test_max_rounds_cap_terminates(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path, tool_max_rounds=2)
    while True:
        harness.tool_call_round()
        if len(harness.llm_rounds) >= 10:
            break
    reply = asyncio.run(orch._agentic_reply("endless tooling"))
    assert "didn't get a final answer" in reply
    # 1 initial round + 2 continuation rounds (cap), no more (AC5 floor).
    assert len(harness.llm_payloads) == 3


def test_no_speech_reply_is_spoken(monkeypatch, tmp_path):
    harness = Harness(monkeypatch, tmp_path, harness_mode="chat")

    async def no_transcript(wav):
        return None

    monkeypatch.setattr(orch, "_transcript_of", no_transcript)
    result = asyncio.run(orch._process_utterance(b"silence"))
    assert result["status"] == "no-speech"
    assert result["reply"] == harness.settings.no_speech_reply
    assert harness.spoken == [harness.settings.no_speech_reply]


def test_activity_state_shows_running_tool(monkeypatch, tmp_path):
    # Uses the REAL _run_tool (real execute_tool + threadpool), fake state sink.
    harness = Harness(monkeypatch, tmp_path)
    monkeypatch.setattr(orch, "_run_tool", _REAL_RUN_TOOL)
    (tmp_path / "notes.txt").write_text("SECRET-CONTENT", encoding="utf-8")
    result = asyncio.run(
        orch._run_tool({"id": "c1", "name": "fs.read", "arguments": '{"path": "notes.txt"}'})
    )
    assert "SECRET-CONTENT" in result
    assert "tool:fs.read" in harness.states


def test_real_tool_results_never_reach_speech(monkeypatch, tmp_path):
    # Full agentic loop with the REAL tool executor: the file contents the
    # model sees must never appear in anything spoken (issue #3 AC2).
    harness = Harness(monkeypatch, tmp_path)
    monkeypatch.setattr(orch, "_run_tool", _REAL_RUN_TOOL)
    (tmp_path / "notes.txt").write_text("SECRET-CONTENT", encoding="utf-8")
    harness.tool_call_round()
    harness.text_round("I read your notes")
    reply = asyncio.run(orch._agentic_reply("read my notes"))
    assert reply == "I read your notes"
    assert harness.spoken == ["On it: read the file notes.txt."]
    assert not any("SECRET-CONTENT" in text for text in harness.spoken)
