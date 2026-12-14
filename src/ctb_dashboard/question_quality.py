"""Select the strongest available question model using recent CLI quota reports.

No model calls for discovery. No attempt to translate token counts into a plan
balance. Expired or stale observations have unknown remaining capacity.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import time

from . import tech_help, usage

MAX_AGE = 1800


@dataclass(frozen=True)
class Option:
    provider: str
    model: str
    label: str
    effort: str
    remaining: float | None
    at: int = 0


def _fresh(limits, at, now):
    if at < now-MAX_AGE or at > now+60:
        return None
    live = [q["remaining"] for q in limits if not q["reset"] or q["reset"]>now]
    return (min(live),int(at)) if live else None


def _latest(root, pattern, n):
    try:
        files=(f for f in root.glob(pattern) if not f.is_symlink() and f.is_file())
        return sorted(files,key=lambda f:f.stat().st_mtime,reverse=True)[:n]
    except OSError:
        return []


def _codex_quota(now):
    root = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()/"sessions"
    observations=[]
    for path in _latest(root,"*/*/*/rollout-*.jsonl",6):
        try:
            if path.stat().st_mtime < now-MAX_AGE:
                break
            with path.open("rb") as source:
                source.seek(max(0,source.seek(0,2)-(1<<20)))
                rows=source.read(1<<20).splitlines()
        except OSError:
            continue
        for line in reversed(rows):
            if b'"token_count"' not in line[:250]:
                continue
            try:
                obj=json.loads(line)
                p=obj["payload"]
                if obj.get("type")!="event_msg" or p.get("type")!="token_count":
                    continue
                at=datetime.fromisoformat(obj["timestamp"].replace("Z","+00:00")).timestamp()
                report=_fresh(usage._codex_limits(p.get("rate_limits")),at,now)
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
                continue
            if report:
                observations.append(report)
                break
    return max(observations,key=lambda x:x[1],default=(None,0))


def _claude_quota(now):
    observations=[]
    for path in _latest(usage._meter_dir(),"*.jsonl",8):
        snapshots=usage._snapshots(path.stem)
        if snapshots:
            stamp,limits=snapshots[-1]
            report=_fresh(limits,stamp/1000,now)
            if report:
                observations.append(report)
    return max(observations,key=lambda x:x[1],default=(None,0))


def _strength(slug):
    # Quality class first, then generation. Catalog priority instead orders
    # the vendor's everyday default ahead of its most capable model.
    versions=tuple(int(v) for v in re.findall(r"\d+",slug)[:3])
    tier=next((value for tag,value in (("astra",5),("pro",4),("sol",3),("terra",2),("luna",1),
                                       ("mini",0),("nano",-1)) if tag in slug),2)
    return tier,versions


def _effort(remaining,supported):
    allowed=("max","xhigh","high","medium","low")
    if remaining is None or remaining < 20:
        allowed=allowed[2:]
    if remaining is not None and remaining < 5:
        allowed=allowed[3:]
    return next((key for key in allowed if key in supported),None) or "medium"


def ranked(preferred,now=None):
    now=time.time() if now is None else now
    quotas={"codex":_codex_quota(now), "claude":_claude_quota(now)}
    def order(provider):
        remaining,_=quotas[provider]
        return (remaining if remaining is not None else -1,provider==preferred)
    options=[]
    for provider in sorted(quotas,key=order,reverse=True):
        remaining,stamp=quotas[provider]
        if remaining==0:
            continue
        if provider=="claude":
            effort=_effort(remaining,("medium","high","max"))
            for alias in ("fable","opus","sonnet"):
                options.append(Option(provider,alias,"Claude · "+alias.capitalize(),effort,remaining,stamp))
        else:
            catalog=tech_help.codex_catalog()
            if not catalog:
                options.append(Option(provider,"codex","Codex · 기본 모델","high",remaining,stamp))
            for model in sorted(catalog,key=_strength,reverse=True):
                item=catalog[model]
                effort=_effort(remaining,item["efforts"])
                options.append(Option(provider,model,"Codex · "+item["label"],effort,remaining,stamp))
    return options


def explain(preferred,question,history,prompt,result,excerpt):
    options=ranked(preferred)
    blocked=set()
    failure=None
    attempted=0
    start=time.monotonic()
    for option in options:
        if option.provider in blocked:
            continue
        left=int(145-(time.monotonic()-start))
        if attempted>=3 or left<15:
            break
        attempted+=1
        try:
            reply=tech_help.explain(question,history,prompt,result,excerpt,option.model,
                                    effort=option.effort,timeout=min(left,125))
        except tech_help.ChatError as exc:
            # An ambiguous timeout might already have consumed a request.
            # Retry only explicit availability failures, at most three calls.
            if exc.reason not in ("login_required","provider_limit","model_unavailable","launch_failed"):
                raise
            if exc.reason!="model_unavailable":
                blocked.add(option.provider)
            failure=exc
            continue
        reason = ("최근 한도 기록 없음" if option.remaining is None
                  else f"확인한 잔여량 {option.remaining:g}%")
        if attempted>1:
            reason="대체 모델 · "+reason
        return dict(answer=reply, provider=option.provider, model=option.model, label=option.label,
                    effort=option.effort, reason=reason, as_of=option.at*1000)
    if failure:
        raise failure
    raise tech_help.ChatError("두 계정의 사용 한도가 모두 소진됐습니다. 한도가 갱신된 뒤 시도해 주세요.","provider_limit")
