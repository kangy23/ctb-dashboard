"""A model click cannot supply arbitrary slash commands or prompt text."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from ctb_dashboard import tech_help, server, choices
from test_choices import board, HEAD, EMPTY

PATH = "/api/sessions/codex_demo/models"
SLUG = "gpt-6.1-terra"


@pytest.fixture
def models(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    def entry(name, **args):
        return dict({"slug":name, "display_name":"GPT-6.1 Terra","visibility":"list","supported_in_api":True,
                     "supported_reasoning_levels":[{"effort":"low"},{"effort":"high"},{"effort":"bad"}],
                     "default_reasoning_level":"low","instructions":"PRIVATE"}, **args)
    catalog = [entry(SLUG), entry("gpt-none",visibility="hide"),entry("gpt-test",supported_in_api=False),
               entry("--help"),entry("gpt-123\n/status")]
    (tmp_path/"models_cache.json").write_text(json.dumps({"models":catalog}))
    return tech_help.codex_catalog()


def test_server_models(board, models):
    client,log,state,calls = board
    assert list(models)==[SLUG]
    assert client.get(PATH).status_code==403
    state.screen=EMPTY.replace("GPT ·","GPT-6.1 Terra high ·")
    res=client.get(PATH,headers=HEAD)
    assert "PRIVATE" not in res.text
    assert res.json()==dict(provider="codex",models=list(models.values()),current=SLUG,effort="high")
    assert client.post(PATH,json={"model":SLUG}).status_code==403
    for name, effort in (("haiku","low"),("gpt-none","high"),(SLUG,"bad"),("gpt-123\n/status","high")):
        assert client.post(PATH,json=dict(model=name,effort=effort),headers=HEAD).status_code==422
    assert not calls
    res=client.post(PATH,json=dict(model=SLUG,effort="high"),headers=HEAD)
    assert res.status_code==200 and res.json()["applied"]
    assert calls==[("codex_demo","/model "+SLUG+" --reasoning=high")]


def test_model_protects_drafts_and_shell(board,models,monkeypatch):
    client,log,state,calls = board
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *args:EMPTY.replace("› ","› 초안 "))
    assert client.post(PATH,json={"model":SLUG},headers=HEAD).status_code==409
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *args:EMPTY)
    monkeypatch.setattr(server,"pane_has_codex",lambda n: False)
    assert client.post(PATH,json={"model":SLUG},headers=HEAD).status_code==409
    assert not calls


def test_claude_boxes_and_model(board,monkeypatch):
    client,log,state,calls=board
    path=PATH.replace("codex_","claude_")
    blank="───────\n❯ \x1b[2m다음 질문\x1b[0m\n───────\n  help"
    assert choices.claude_box_empty(blank)
    assert not choices.claude_box_empty(blank.replace("❯ ","❯ 비공개"))
    assert not choices.claude_box_empty(blank.replace("❯ ","! "))
    assert not choices.claude_box_empty("❯ 1. Yes")
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *args:blank)
    state.screen=blank
    out=client.get(path,headers=HEAD).json()
    assert {m['id'] for m in out['models']}==set(tech_help.CLAUDE_MODELS)
    assert client.post(path,json={"model":"sonnet","effort":"high"},headers=HEAD).status_code==422
    assert client.post(path,json={"model":"sonnet"},headers=HEAD).json()['submitted']
    assert calls==[("claude_demo","/model sonnet")]


def test_codex_sidechat_contained(monkeypatch, models):
    cwd=[]
    monkeypatch.setenv("CTB_CONTROL_SECRET","PRIVATE")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN","PRIVATE")
    monkeypatch.setenv("TMUX","PRIVATE")
    def run(argv,**kw):
        assert not any("PRIVATE" in v for v in kw['env'].values())
        assert "고유한-질문-9823" not in str(argv)
        assert json.loads(kw['input'])["question"]=="고유한-질문-9823"
        assert argv[1]=="exec" and "--ephemeral" in argv and "--ignore-user-config" in argv
        assert "--ignore-rules" in argv and "read-only" in argv and 'web_search="disabled"' in argv
        assert all(argv[argv.index(s)-1]=="--disable" for s in ("shell_tool","apps","plugins","multi_agent"))
        assert argv[argv.index("--model")+1]==SLUG
        target=Path(argv[argv.index("--output-last-message")+1])
        assert target.parent==Path(kw["cwd"])
        cwd.append(target.parent)
        target.write_text("완료")
        return SimpleNamespace(returncode=0,stdout="PRIVATE",stderr="PRIVATE")
    monkeypatch.setattr(tech_help.subprocess,"run",run)
    assert tech_help.explain("고유한-질문-9823",[],"요청","답변",model=SLUG)=="완료"
    assert not cwd[0].exists()
    with pytest.raises(tech_help.ChatError):
        tech_help.explain("bad",[],"test","test",model="--anything")


def test_chat_model_validation(board,models,monkeypatch):
    client,*_=board
    path=PATH.replace("/models","/result-question")
    body=dict(question="추가 질문",selected_request="요청",selected_answer="답")
    monkeypatch.setattr(tech_help,"explain",lambda *args: args[-1])
    assert client.post(path,json=dict(body,model="--help"),headers=HEAD).status_code==422
    for model in ("codex",SLUG,"sonnet"):
        assert client.post(path,json=dict(body,model=model),headers=HEAD).json()==dict(answer=model)


def test_cache_switch_prompts_are_rechecked_against_live_pane(board,monkeypatch):
    client,log,state,calls=board
    prompt="""Switch model?
Your next response will be slower and use more tokens
This conversation is cached for the current model. Switching to Sonnet 5.5 means the full history gets re-read.
  ❯ 1. Yes, switch to Sonnet 5.5
    2. No, go back
  enter to confirm · esc to cancel"""
    state.screen=prompt
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *args:state.screen)
    monkeypatch.setattr(server,"send_key",lambda *args:calls.append(args))
    path=PATH.replace("codex_","claude_")
    assert client.get(path,headers=HEAD).json()["pending"]=="sonnet"
    for m in ("haiku","opus"):
        assert client.post(path,json=dict(model=m,resolve="confirm"),headers=HEAD).status_code==409
    state.screen=prompt.replace("Switch model?","Approve this command?")
    assert client.post(path,json=dict(model="sonnet",resolve="confirm"),headers=HEAD).status_code==409
    assert not calls
    state.screen=prompt
    assert client.post(path,json=dict(model="sonnet",resolve="cancel"),headers=HEAD).status_code==200
    assert calls==[("%8","Escape")]
