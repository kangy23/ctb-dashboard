"""Recognise questions addressed to the user. Never turn arbitrary lists or
tool approval dialogs into actions. Only public titles and labels leave here.
"""
from __future__ import annotations

import hashlib
import json
import re

from .codex_state import input_index, box_end_index
from .session_readiness import free_text_row


def _label(s, limit):
    if not isinstance(s, str) or len(s) > limit or any(
            (ord(c) < 32 and c not in '\n\t\r') or ord(c) == 127 for c in s):
        return ""
    return " ".join(s.split())


def _question(uid, title, options, when):
    title = _label(title, 1500)
    if not title or not isinstance(options, list) or not 1 <= len(options) <= 12:
        return None
    clean = [_label(v, 600) for v in options]
    if not all(clean) or len(set(clean)) != len(clean):
        return None
    content = json.dumps([uid, title, clean], ensure_ascii=False).encode()
    return dict(id=hashlib.sha256(content).hexdigest()[:24], title=title,
                options=clean, time=when)


def _json(value):
    if isinstance(value, str) and len(value) <= 64000:
        try:
            obj = json.loads(value)
            if isinstance(obj, dict):
                return obj
        except (ValueError, RecursionError):
            pass
    return {}


def codex_questions(call, uid, when):
    """Wait for the tool to acknowledge delivery before showing its choices."""
    if call.get("name") != "request_user_input_async" or call.get("status") == "failed":
        return []
    questions = _json(call.get("arguments")).get("questions")
    if not isinstance(questions, list):
        return []
    out = []
    for n, q in enumerate(questions[:12]):
        if not isinstance(q, dict):
            continue
        choice = _question([uid, n], q.get("title"), q.get("options"), when)
        if choice:
            out.append(choice)
    return out


def delivered(output):
    return _json(output).get("accepted") is True


def reply_text(question, option):
    return f'「{question["title"]}」에 대한 제 답은 “{option}”입니다.'


_NUMBER = re.compile(r"^(?:❯\s*|\s+)([1-9])\.\s+(.+)$")
_RULE = re.compile(r"^\s*─{5,}\s*$")


def claude_question(screen):
    """A live single-select AskUserQuestion with an unused free-text field.

    Re-check the same shape at send time. Multi-select, permission dialogs and
    a partly typed answer must stay under direct control of the terminal.
    """
    field = free_text_row(screen)
    if not field or field[0] < 3:
        return None
    rows = [s.rstrip() for s in screen.splitlines() if s.strip()][-65:]
    if len(rows) < 9:
        return None
    free = _NUMBER.match(rows[-4])
    if not free or free[2].strip() != "Type something." or int(free[1]) != field[0]:
        return None
    top = next((i for i in range(len(rows)-5, -1, -1) if _RULE.match(rows[i])), None)
    if top is None or not rows[top+1].strip().startswith("☐"):
        return None
    prompt, options = [], []
    for line in rows[top+2:-4]:
        m = _NUMBER.match(line)
        if m:
            if int(m[1]) != len(options)+1 or m[2].lstrip().startswith("["):
                return None
            options.append(m[2])
        elif not options:
            prompt.append(line.strip())
    if len(options) != field[0]-1:
        return None
    return _question(["claude",rows[top+1].strip()], " ".join(prompt), options, 0)


_SGR = re.compile(r"\x1b\[([\d;:]*)m")


def codex_box_empty(screen):
    """Blank composer or dim placeholder. Do not append to a real draft."""
    raw = screen.split("\n")
    lines = [_SGR.sub("", r) for r in raw]
    box = input_index(lines)
    if box is None:
        return False
    end = box_end_index(lines, box)
    if end is None or any(s.strip() for s in lines[box+1:end]):
        return False
    text = lines[box][1:].strip()
    if not text:
        return True
    if re.match(r"^\d+\.\s", text):
        return False
    return _only_placeholder(raw[box].split("›", 1)[-1])


def claude_box_empty(screen):
    """Claude's composer can contain a dim suggested follow-up, or a draft."""
    raw = screen.splitlines()
    lines = [_SGR.sub("", r) for r in raw]
    rules = [i for i, line in enumerate(lines) if line.startswith("─────")]
    if len(rules) < 2:
        return False
    start, end = rules[-2]+1, rules[-1]
    if start >= end or not lines[start].startswith("❯") or any(s.strip() for s in lines[start+1:end]):
        return False
    return _only_placeholder(raw[start].split("❯", 1)[-1])


def _only_placeholder(tail):
    # Both apps paint the placeholder using SGR 2 and a typed draft normally.
    dim = False
    pos = 0
    for match in _SGR.finditer(tail):
        if tail[pos:match.start()].strip() and not dim:
            return False
        for value in match[1].split(";"):
            # RGB and indexed colour arguments can contain the number 2.
            # They are not a dim flag on a placeholder.
            if value in ("38", "48", "58"):
                break
            if value in ("", "0", "22"):
                dim = False
            elif value == "2":
                dim = True
        pos = match.end()
    return dim or not tail[pos:].strip()
