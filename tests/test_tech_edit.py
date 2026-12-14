from pathlib import Path
from types import SimpleNamespace
import pytest
from ctb_dashboard import tech_help
from test_tech_help import client, AUTH


def test_help_provider_and_forbidden_model(client,monkeypatch):
    seen=[]
    def ask(system,data,model="haiku",**kw):
        seen.append((model,data))
        return '확인 완료'
    monkeypatch.setattr(tech_help,"_ask",ask)
    for model in ("codex","sonnet"):
        r=client.post("/api/tech-help",json=dict(question="문제",model=model),headers=AUTH)
        assert r.status_code==200 and r.json()==dict(answer="확인 완료")
        assert seen[-1]==(model,dict(diagnostics={},previous=[],question="문제"))
    assert client.post("/api/tech-help",json=dict(question="문제",model="--unsafe"),headers=AUTH).status_code==422
    assert len(seen)==2


def test_model_output_is_only_display_choices(client,monkeypatch):
    output='{"answer":"글자 확대","changes":{"size":"large","theme":"dark"}}'
    def ask(system,data,model):
        assert data["current"]==dict(appearance_expected) and model=="codex"
        return output
    appearance_expected={"size":"normal"}
    monkeypatch.setattr(tech_help,"_ask",ask)
    def send():
        return client.post("/api/tech-help",json=dict(question="더 크게",model="codex",
            edit=True,appearance={"size":"normal","script":"PRIVATE","theme":"n/a"}),headers=AUTH)
    r=send()
    assert r.json()==dict(answer="글자 확대",changes={"size":"large","theme":"dark"})
    for output in ('{"answer":"hi","changes":{"script":"javascript:bad()"}}',
                   '{"answer":"bad","changes":{"size":"large","theme":"url(x)"}}',
                   '{"answer":"bad","changes":[1,2]}', "PRIVATE"):
        r=send()
        assert r.status_code==502 and "PRIVATE" not in r.text


def test_development_tab_never_runs_the_user_text(client,monkeypatch):
    calls=[]
    monkeypatch.setattr(tech_help.subprocess,"run",lambda argv,**kw:calls.append(argv) or SimpleNamespace(returncode=0))
    path="/api/tech-help/editor"
    assert client.post(path,json={}).status_code==403
    assert client.post(path,json={"model":"prompt;run"},headers=AUTH).status_code==422
    assert not calls
    reply=client.post(path,json=dict(model="codex",path="/something",text="PRIVATE"),headers=AUTH)
    assert reply.status_code==200 and reply.json()['session'].startswith("codex_dashboard-edit-")
    args=calls[0]
    assert args[:2]==["tmux","new-session"]
    assert "--sandbox workspace-write" in args[-1]
    assert (Path(args[args.index("-c")+1])/"src/ctb_dashboard/templates/index.html").is_file()
    assert all(t not in str(args) for t in ("PRIVATE","/something","dangerously"))
