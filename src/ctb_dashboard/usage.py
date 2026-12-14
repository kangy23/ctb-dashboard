"""Per-answer token accounting and time-stamped provider quota snapshots.

The Claude status-line entry point at the end runs as an isolated script. It
never saves its stdin. Only whitelisted percentages and times leave the process.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
import shlex
import sys
import time

_SESSION = re.compile(r"^[a-f0-9-]{8,64}$")
_FIELDS = ("input", "output", "cache_read", "cache_write", "reasoning", "total")


def _count(x):
    return x if type(x) is int and 0 <= x < 2**53 else 0


def _dict(v):
    return v if isinstance(v,dict) else {}


def _tokens(data, claude=False):
    data = _dict(data)
    if not any(type(data.get(k)) is int for k in ("input_tokens","output_tokens","total_tokens")):
        return {}
    incoming = _count(data.get("input_tokens"))
    out = _count(data.get("output_tokens"))
    read = _count(data.get("cache_read_input_tokens" if claude else "cached_input_tokens"))
    write = _count(data.get("cache_creation_input_tokens" if claude else "cache_write_input_tokens"))
    # Claude separates cache inputs. Codex includes them in input_tokens.
    if claude:
        incoming += read + write
    total = incoming + out if claude else _count(data.get("total_tokens")) or incoming+out
    return dict(input=incoming, output=out, cache_read=read, cache_write=write,
                reasoning=_count(data.get("reasoning_output_tokens")), total=total)


def _quota(value, minutes, claude=False):
    value = _dict(value)
    pct = value.get("used_percentage" if claude else "used_percent")
    if type(pct) not in (int,float) or not 0 <= pct <= 100 or not math.isfinite(pct):
        return None
    if not _count(minutes) or minutes > 527040:
        return None
    return {"minutes":minutes,"remaining":round(100-pct,2),"reset":_count(value.get("resets_at"))}


def _codex_limits(value):
    data = _dict(value)
    if data.get("limit_id") not in ("codex", None):
        return []
    windows = [_dict(data.get(k)) for k in ("primary","secondary")]
    return [q for w in windows if (q := _quota(w,w.get("window_minutes")))]


def _meter_dir():
    return Path(os.environ.get("CTB_STATE_DIR") or "~/.claude-ops").expanduser()/"answer-usage"


def statusline_settings():
    """Settings passed to this process only. Preserve existing status lines."""
    options = {}
    if os.environ.get("CTB_CLAUDE_USAGE") == "1":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()
        settings = home / "settings.json"
        try:
            custom = settings.exists() and "statusLine" in json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            custom = True
        if not custom:
            cmd = shlex.join([sys.executable, "-I", str(Path(__file__).resolve()), str(_meter_dir())])
            options["statusLine"] = {"type":"command", "command":cmd}
    if os.environ.get("CTB_PORTABLE_INDEX") == "1" and os.environ.get("CTB_CLAUDE_HOOK_DIR"):
        target = str(Path(os.environ["CTB_CLAUDE_HOOK_DIR"]).expanduser())
        hook = str(Path(__file__).resolve().with_name("portable_hook.py"))
        cmd = shlex.join([sys.executable, "-I", "-S", hook, target]) + " || true"
        options["hooks"] = {
            key: [{"hooks":[{"type":"command", "command":cmd, "timeout":3}]}]
            for key in ("SessionStart", "UserPromptSubmit", "Stop")
        }
    return " --settings " + shlex.quote(json.dumps(options)) if options else ""


def write_snapshot(data, root, now):
    sid = data.get("session_id")
    if not isinstance(sid,str) or not _SESSION.fullmatch(sid):
        return
    limits = _dict(data.get("rate_limits"))
    state = {}
    labels = []
    for name, minutes, label in (("five_hour",300,"5h"),("seven_day",10080,"7d")):
        q = _quota(limits.get(name),minutes,True)
        if q:
            state[name]={"used_percentage":round(100-q["remaining"],2),"resets_at":q["reset"]}
            labels.append(f'{label} {q["remaining"]:g}%')
    if not state:
        return
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    path = root/(sid+".jsonl")
    # The snapshot is tied to the exact Claude session. A later account's
    # current quota must never be projected onto unrelated old answers.
    line = (json.dumps([now,state],separators=(",",":"))+"\n").encode()
    flags = os.O_WRONLY|os.O_APPEND|os.O_CREAT|getattr(os,"O_NOFOLLOW",0)
    fd = os.open(path,flags,0o600)
    try:
        os.write(fd,line)
    finally:
        os.close(fd)
    return "잔여 " + " · ".join(labels)


def _snapshots(sid):
    if not isinstance(sid,str) or not _SESSION.fullmatch(sid):
        return []
    rows=[]
    try:
        with (_meter_dir()/(sid+".jsonl")).open("rb") as src:
            if src.seek(0,2)>1<<20:
                src.seek(-(1<<20),2)
                src.readline()
            else:
                src.seek(0)
            for row in src:
                try:
                    at,data=json.loads(row)
                    if not _count(at) or not isinstance(data,dict):
                        continue
                    limits=[v for k,m in (("five_hour",300),("seven_day",10080))
                            if (v:=_quota(data.get(k),m,True))]
                    if limits:
                        rows.append((at,limits))
                except (ValueError,TypeError,RecursionError):
                    pass
    except OSError:
        pass
    return rows


@dataclass
class Meter:
    provider: str = ""
    total: dict = field(default_factory=dict)
    limits: list = field(default_factory=list)
    at: int = 0
    sid: str = ""
    authoritative: bool = False
    _messages: dict = field(default_factory=dict)

    def claude(self, row, uid):
        message = _dict(row.get("message"))
        usage = _tokens(message.get("usage"),True)
        if not usage:
            return
        self.provider = "Claude"
        self.sid = row.get("sessionId") or self.sid
        key = message.get("id") or row.get("requestId") or uid
        if not isinstance(key,str):
            return
        # Claude writes one copy of the usage on every content block.
        prior = self._messages.get(key, {})
        for k in _FIELDS:
            self.total[k] = self.total.get(k,0) + usage[k]-prior.get(k,0)
        self._messages[key] = usage

    def codex_record(self,payload):
        usage = _tokens(payload.get("turn_token_usage"))
        if usage:
            self.provider = "Codex"
            self.authoritative = True
            self.total = usage

    def codex_count(self,payload,when,previous):
        info = _dict(payload.get("info"))
        counts = _tokens(info.get("total_token_usage"))
        last = _tokens(info.get("last_token_usage"))
        self.provider = "Codex"
        if not self.authoritative and counts and previous and counts["total"]>=previous["total"]:
            for k in _FIELDS:
                self.total[k]=self.total.get(k,0)+max(0,counts[k]-previous[k])
        elif not self.authoritative and last:
            for k in _FIELDS:
                self.total[k]=self.total.get(k,0)+last[k]
        elif not self.authoritative and counts and not previous:
            self.total=counts.copy()
        limits = _codex_limits(payload.get("rate_limits"))
        if limits:
            self.limits, self.at=limits,when
        return counts or previous

    def public(self,finished,cache,next_start):
        if not self.provider or not finished:
            return {}
        limits, at=self.limits,self.at
        if self.provider=="Claude" and self.sid:
            if self.sid not in cache:
                cache[self.sid]=_snapshots(self.sid)
            # A status line can render just before or just after the message.
            # Use only a near-contemporaneous sample from the same session.
            candidates=[r for r in cache[self.sid] if finished-15_000<=r[0]<=finished+30_000
                        and (not next_start or r[0]<next_start)]
            if candidates:
                at,limits=min(candidates,key=lambda r:(r[0]<finished,abs(r[0]-finished)))
        if not limits and not self.total:
            return {}
        return dict(provider=self.provider, **self.total, limits=limits, as_of=at)


if __name__=="__main__":
    try:
        data = _dict(json.loads(sys.stdin.buffer.read(1<<20)))
        label = write_snapshot(data,Path(sys.argv[1]),int(time.time()*1000))
        if label:
            print(label)
    except (OSError, ValueError, TypeError, RecursionError, IndexError):
        pass
