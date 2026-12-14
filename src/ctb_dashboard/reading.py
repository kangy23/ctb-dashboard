"""A small in-memory index of human requests and completed answers.

A user can steer an active turn several times. Retain each human message,
but associate one final answer with that entire turn. No tool output,
reasoning, hidden instructions or input box content is a request or answer.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from html import escape

from . import answer_source, choices
from .usage import Meter
from .request_progress import progress

MAX_REQUESTS = 120
MAX_CHARS = 350_000
MAX_MARKDOWN = 60_000
_WRAPPERS = (
    "<task-notification>", "<system-reminder>", "<environment_context>",
    "<user_instructions>", "<teammate-message", "<command-", "<local-command-",
    "<turn_aborted>", "<permissions instructions>", "<skills_instructions>",
    "<developer_instructions>", "<command_sessions>", "<current_time_reminder>",
    "# AGENTS.md instructions for ", "# AGENTS.md instructions\n\n<INSTRUCTIONS>",
)


def _human(value):
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or text.startswith(_WRAPPERS) or text.startswith("[Request interrupted"):
        return ""
    return text


def _text(blocks, kind):
    if isinstance(blocks, str):
        return blocks.strip()
    return "\n".join(b["text"] for b in blocks if isinstance(b, dict)
                     and b.get("type") == kind and isinstance(b.get("text"), str)).strip()


def _format(answer):
    # Large code blocks should not hold up the result feed's next refresh.
    if len(answer) <= MAX_MARKDOWN:
        try:
            return answer_source.render_html(answer)
        except (RecursionError, ValueError, TypeError, IndexError):
            pass
    return "<pre>" + escape(answer) + "</pre>"


@dataclass
class Turn:
    id: str
    requests: list = field(default_factory=list)
    state: str = "open"
    answer: str = ""
    finished: int = 0
    message_id: str = ""
    html: str | None = None
    meter: Meter = field(default_factory=Meter)

    def public(self):
        if self.html is None:
            self.html = _format(self.answer) if self.answer else ""
        return dict(id=self.id, requests=list(self.requests), state=self.state,
                    answer=self.answer, html=self.html, finished=self.finished)


class Conversation:
    def __init__(self):
        self.turns = deque()
        self.count = self.chars = 0
        self.child = False
        self.candidate = ""
        self.task = None
        self.last_counts = {}
        self.active_meter = None
        self.prompts = []
        self.pending_calls = {}
        self.phased = False

    @property
    def current(self):
        return self.turns[-1] if self.turns else None

    @property
    def current_id(self):
        return self.current.id if self.current and not self.child else ""

    def _trim(self):
        while self.count > MAX_REQUESTS or self.chars > MAX_CHARS:
            first = self.turns[0]
            if len(first.requests) == 1 and len(self.turns) == 1:
                break
            self.chars -= len(first.requests.pop(0)["text"])
            self.count -= 1
            if not first.requests:
                self.chars -= len(self.turns.popleft().answer)

    def _end(self, reason="unknown"):
        self.pending_calls.clear()
        if reason == "stopped":
            self.prompts.clear()
        if self.current and self.current.state == "open":
            self.current.state = reason
        self.candidate = ""
        self.phased = False

    def _request(self, text, uid, when):
        text = _human(text)
        if not text:
            return
        # A reply can arrive after task_complete and start a new turn.
        # Preserve the other questions in that case. A new topic clears them.
        answers = {choices.reply_text(q, opt):q for q in self.prompts for opt in q["options"]}
        lines = text.splitlines()
        if all(line in answers for line in lines):
            matches = [answers[line] for line in lines]
        else:
            matches = [q for q in self.prompts if text in q["options"]]
            if len(matches)!=1:
                matches = []
        for matched in matches:
            if matched in self.prompts:
                self.prompts.remove(matched)
        if not self.current or self.current.state != "open":
            if not matches:
                self.prompts.clear()
            self.pending_calls.clear()
            self.turns.append(Turn(uid))
            self.active_meter = self.current.meter
        text = text[:MAX_CHARS] + ("…" if len(text) > MAX_CHARS else "")
        self.current.requests.append(dict(id=uid, time=when, text=text))
        self.count += 1
        self.chars += len(text)
        self.candidate = ""
        self._trim()

    def _answer(self, text, when, message_id=""):
        t = self.current
        if not text or not t:
            return
        if t.state == "answered" and message_id and message_id == t.message_id:
            text = t.answer + "\n\n" + text
        elif t.state != "open":
            return
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + "\n…"
        self.chars += len(text) - len(t.answer)
        t.answer, t.finished, t.state, t.message_id = text, when, "answered", message_id
        t.html = None
        self.candidate = ""
        self._trim()

    def record(self, row, uid, when):
        kind = row.get("type")
        p = row.get("payload") or {}
        if kind == "session_meta":
            src = p.get("source")
            self.child = (isinstance(src, dict) and "subagent" in src) or bool(p.get("parent_thread_id"))
        if self.child or row.get("isSidechain") or row.get("isMeta"):
            return
        if self.current and self.current.state=="open" and self.current.requests:
            amount = progress(row)
            if amount:
                latest = self.current.requests[-1]
                self.current.requests[-1] = {**latest, "progress":amount}
        if kind == "user":
            text = answer_source._claude_prompt_text(row)
            content = (row.get("message") or {}).get("content")
            if isinstance(content, str) and content.startswith("[Request interrupted"):
                self._end("stopped")
            elif text:
                self._request(text, uid, when)
        elif kind == "assistant":
            msg = row.get("message") or {}
            if self.active_meter and self.current and not row.get("isApiErrorMessage") and (
                    self.current.state == "open" or (msg.get("id") and msg.get("id") == self.current.message_id)):
                self.active_meter.claude(row,uid)
            if msg.get("stop_reason") in ("end_turn", "stop_sequence") and not row.get("isApiErrorMessage"):
                self._answer(_text(msg.get("content") or [], "text"), when, msg.get("id", ""))
        elif kind == "token_usage_record" and self.active_meter:
            if not self.task or not p.get("turn_id") or p.get("turn_id")==self.task:
                self.active_meter.codex_record(p)
        elif kind == "event_msg":
            event = p.get("type")
            if event == "task_started":
                if not p.get("turn_id") or p.get("turn_id") != self.task:
                    self._end()
                    self.active_meter = None
                self.task = p.get("turn_id")
            elif event == "token_count":
                meter = self.active_meter or Meter()
                self.last_counts = meter.codex_count(p,when,self.last_counts)
            elif event == "user_message":
                self._request(p.get("message"), uid, when)
            elif event == "item_completed":
                item = p.get("item") or {}
                if item.get("type") == "UserMessage":
                    self._request(_text(item.get("content") or [], "text"), uid, when)
            elif event == "task_complete":
                # Old rollouts lack phase. Only accept a message after the
                # matching completion event, never a live commentary update.
                last = p.get("last_agent_message")
                if not self.phased:
                    self._answer(self.candidate or (last if isinstance(last, str) else ""), when)
                self._end()
            elif event == "turn_aborted":
                self._end("stopped")
        elif kind == "response_item" and p.get("type") in ("function_call", "function_call_output"):
            call_id = p.get("call_id")
            if not self.current or self.current.state != "open" or not isinstance(call_id, str) or not call_id:
                return
            if p["type"] == "function_call":
                questions = choices.codex_questions(p, uid, when)
                if questions:
                    if len(self.pending_calls) >= 12:
                        self.pending_calls.pop(next(iter(self.pending_calls)))
                    self.pending_calls[call_id] = questions
            else:
                questions = self.pending_calls.pop(call_id, [])
                if questions and choices.delivered(p.get("output")):
                    for q in questions:
                        self.prompts = [old for old in self.prompts if old["title"] != q["title"]]
                        self.prompts.append(q)
                    self.prompts = self.prompts[-12:]
        elif kind == "response_item" and p.get("type") == "message" and p.get("role") == "assistant":
            if p.get("phase"):
                self.phased = True
            if p.get("phase") == "final_answer":
                self._answer(_text(p.get("content") or [], "output_text"), when)
            elif not p.get("phase"):
                self.candidate = _text(p.get("content") or [], "output_text")[:MAX_CHARS]

    def public(self):
        turns = [t.public() for t in self.turns] if not self.child else []
        snapshots = {}
        for index, turn in enumerate(turns):
            next_start = turns[index+1]["requests"][0]["time"] if index+1 < len(turns) else 0
            usage = self.turns[index].meter.public(turn["finished"],snapshots,next_start)
            if usage:
                turn["usage"] = usage
        if turns and self.prompts:
            turns[-1]["questions"] = list(self.prompts)
        return turns
