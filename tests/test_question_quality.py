from datetime import datetime,timezone
import json
import os
from pathlib import Path

import pytest
from ctb_dashboard import question_quality as qq, tech_help, usage
from test_reading import board, ASK, HEAD, BODY

NOW = 1800000000
SLUG="gpt-6.3-astra"


@pytest.fixture
def capacity(monkeypatch,tmp_path):
    home=tmp_path/'test codex home'
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME",str(home))
    monkeypatch.setenv("CTB_STATE_DIR",str(tmp_path))
    models=[]
    for slug in ("gpt-6.2-sol","gpt-6.1-astra", SLUG):
        models.append({"visibility":"list","supported_in_api":True,"display_name":slug.upper(),"slug":slug,
                       "supported_reasoning_levels":[dict(effort=x) for x in ("medium","high","max","ultra","persistent")]})
    (home/"models_cache.json").write_text(json.dumps({"models":models}))
    path=home/"sessions"/"2026"/"12"/"14"
    path.mkdir(parents=True)
    def write(claude,codex,then=NOW,reset=NOW+3000):
        if claude is not None:
            usage.write_snapshot(dict(session_id='abcde999',rate_limits={'seven_day':
                {'used_percentage':100-claude,'resets_at':reset}}),usage._meter_dir(),then*1000)
        if codex is not None:
            log=path/"rollout-check.jsonl"
            data={"type":"event_msg","timestamp":datetime.fromtimestamp(then,timezone.utc).isoformat(),
                  "payload":{"type":"token_count","rate_limits":{"primary":{"used_percent":100-codex,
                         "window_minutes":300,"resets_at":reset},"secondary":{"used_percent":18,"window_minutes":10080,"resets_at":reset}}}}
            log.write_text(json.dumps(data)+"\n")
            os.utime(log,(then,then))
    return write


@pytest.mark.parametrize("claude,codex,model,effort",[
    (30,75,SLUG,"max"),(89,90,"fable","max"),(0,8,SLUG,"high"),(3,0,"fable","medium"),
    (None,70,SLUG,"max"),(None,None,"fable","high"),(10,10,"fable","high"),
])
def test_rank_by_tightest_available_limit(capacity,claude,codex,model,effort):
    capacity(claude,codex)
    pick=qq.ranked("claude",NOW)[0]
    assert (pick.model,pick.effort)==(model,effort)


def test_ignore_expired_stale_or_empty_quota(capacity):
    capacity(0,0)
    assert not qq.ranked("codex",NOW)
    assert all(x.remaining is None for x in qq.ranked("codex",NOW+1801))
    capacity(99,20,reset=NOW-1)
    assert all(x.remaining is None for x in qq.ranked("codex",NOW))


def test_auto_endpoint_fallback_and_no_ambiguous_retry(board,capacity,monkeypatch):
    client,_=board
    capacity(30,60)
    monkeypatch.setattr(qq.time,"time",lambda:NOW)
    calls=[]
    def answer(*args,effort,timeout):
        calls.append((args[-1],effort))
        if args[-1]==SLUG:
            raise tech_help.ChatError("한도 초과","provider_limit")
        return "대체 모델의 설명"
    monkeypatch.setattr(tech_help,"explain",answer)
    body={**BODY,"model":"auto"}
    assert client.post(ASK,json=body).status_code==403
    res=client.post(ASK,headers=HEAD,json=body)
    assert res.status_code==200 and res.json()["provider"]=="claude" and "대체" in res.json()["reason"]
    assert calls==[(SLUG,"max"),("fable","max")]
    calls.clear()
    def timeout(*args,**kw):
        calls.append(1)
        raise tech_help.ChatError("응답 지연","timeout")
    monkeypatch.setattr(tech_help,"explain",timeout)
    assert client.post(ASK,headers=HEAD,json=body).status_code==502
    assert calls==[1]
    calls.clear()
    capacity(0,0)
    assert client.post(ASK,headers=HEAD,json=body).status_code==502
    assert not calls
