"""Bounded, explicit measurements only. Never infer a percentage from time."""
from __future__ import annotations

import json
import re

_PROGRESS = re.compile(
    r"^[ \t.•●⏺│└]*?(?:진행(?:률)?|progress)\s*(?:\[([^\]\r\n]{1,42})\])?\s*[:：]\s*"
    r"(\d{1,10})\s*(?:(%)|/\s*(\d{1,10}))\s*$", re.I,
)


def measurement(text, *, named=False):
    if not isinstance(text,str):
        return None
    tail=text[-48000:]
    if "진행" not in tail and "progress" not in tail.lower():
        return None
    for line in reversed(tail.splitlines()):
        if len(line)>200:
            continue
        match=_PROGRESS.fullmatch(line)
        if not match:
            continue
        stage,value,pct,total=match.groups()
        done=int(value)
        size=100 if pct else int(total)
        if not 0<=done<=size or not size:
            continue
        public_stage=stage if named and stage and re.fullmatch(r"[\w 가-힣·-]{1,36}",stage) else ""
        return dict(done=done,total=size,stage=public_stage or ("실행 단계" if stage else "작업"),
                    percent=100 if done==size else min(99,done*100//size), ratio=not bool(pct))
    return None


def plan(steps):
    if not isinstance(steps,list) or not 1<=len(steps)<=1000:
        return None
    states=[step.get("status") for step in steps if isinstance(step,dict)]
    if len(states)!=len(steps) or not all(s in ("completed","in_progress","pending") for s in states):
        return None
    done=states.count("completed")
    return dict(done=done,total=len(states),stage="계획 단계",percent=done*100//len(states),ratio=True)


def tool_measurement(raw):
    # New Codex rollouts encode tool output as an array of input_text parts.
    # Ignore image data, arbitrary metadata, hidden reasoning and the tool name.
    if isinstance(raw, list):
        for part in reversed(raw[-64:]):
            if isinstance(part, dict) and part.get("type") in ("input_text", "output_text", "text"):
                if amount := measurement(part.get("text")):
                    return amount
        return None
    if isinstance(raw, str) and raw.startswith("{") and len(raw) <= 128000:
        try:
            body = json.loads(raw)
            if isinstance(body, dict):
                raw = body.get("output")
        except (ValueError, RecursionError):
            pass
    return measurement(raw)


def progress(row):
    kind=row.get("type")
    if kind=="response_item":
        p=row.get("payload") or {}
        if not isinstance(p,dict):
            return None
        if p.get("type")=="message" and p.get("role")=="assistant" and p.get("phase")=="commentary":
            content = p.get("content")
            if not isinstance(content, list):
                return None
            for item in reversed(content):
                if isinstance(item,dict) and item.get("type")=="output_text":
                    if amount:=measurement(item.get("text"),named=True):
                        return amount
        if p.get("type") in ("function_call_output","custom_tool_call_output"):
            return tool_measurement(p.get("output"))
        if p.get("type")=="function_call" and p.get("name")=="update_plan" and p.get("status")!="failed":
            try:
                args=p.get("arguments")
                if isinstance(args,str) and len(args)<=64000:
                    args=json.loads(args)
                if isinstance(args,dict):
                    return plan(args.get("plan"))
            except (ValueError,RecursionError):
                return None
    elif kind in ("assistant","user"):
        msg=row.get("message") or {}
        if not isinstance(msg, dict):
            return None
        content=msg.get("content")
        if not isinstance(content,list):
            return None
        for item in reversed(content):
            if not isinstance(item,dict):
                continue
            if kind=="assistant":
                if item.get("type")=="text":
                    if amount:=measurement(item.get("text"),named=True):
                        return amount
                if item.get("type")=="tool_use" and item.get("name")=="TodoWrite":
                    data = item.get("input")
                    return plan(data.get("todos")) if isinstance(data, dict) else None
            if kind=="user" and item.get("type")=="tool_result":
                if amount := tool_measurement(item.get("content")):
                    return amount
    return None
