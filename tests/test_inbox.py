import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from ctb_dashboard import inbox, session_create as sc, server, session_upload


@pytest.fixture
def setup(tmp_path,monkeypatch):
    root=tmp_path/"projects"
    monkeypatch.setenv("CTB_PROJECTS_ROOT",str(root))
    monkeypatch.setenv("HOME",str(tmp_path))
    monkeypatch.setattr(sc, "_live_sessions",set)
    monkeypatch.setattr(server, "_CONTROL_SECRET","fixture")
    launches=[]
    for name in ("launch_session","launch_shell_session"):
        monkeypatch.setattr(sc,name,lambda n,p,kind=name:launches.append((kind,n,p)))
    return root, launches, TestClient(server.app,headers={"X-CTB-Secret":"fixture"})


def test_inbox_distinct_readable_workspaces(setup):
    root, launches, client=setup
    for selection in ({},{"agent":"codex"},{"shell":True}):
        res=client.post("/api/sessions/create",json=dict(unassigned=True,**selection))
        assert res.status_code==200
        data=res.json()
        assert data["unassigned"] and not data["project_created"] and data["project"] is data["worktree"] is None
        path=Path(data["path"])
        assert path.is_dir() and path.parent==root and not list(path.iterdir())
        assert path.stat().st_mode&0o777==0o700
        assert data["session"].startswith(selection.get("agent","claude")+"_inbox-")
        assert session_upload.project_for(str(path))==(root,path.name)
        assert launches[-1][0]==("launch_shell_session" if selection.get("shell") else "launch_session")
    assert not sc.list_projects()["projects"]
    assert len(set(x[2] for x in launches))==3


@pytest.mark.parametrize("other",[dict(project="abc"),dict(new_project="abc"),dict(worktree="trial"),dict(agent="codex",shell=True)])
def test_no_ambiguous_project(setup,other):
    root,launches,client=setup
    assert client.post("/api/sessions/create",json=dict(unassigned=True,**other)).status_code==400
    assert not root.exists() and not launches


def test_cleanup_if_tmux_refuses(setup,monkeypatch):
    root,*_=setup
    def fail(*args):
        raise sc.CreateError("tmux_failed","test")
    monkeypatch.setattr(sc,"launch_session",fail)
    with pytest.raises(sc.CreateError):
        sc.create_session(unassigned=True)
    assert not list(root.iterdir())


@pytest.fixture
def history(setup,monkeypatch):
    root,*_=setup
    path=inbox.new_directory(root)
    state=Path.home()/".local/share/cs"
    state.mkdir(parents=True)
    entry=dict(path=str(path),session="codex_work",agent="codex")
    record=dict(agent="codex",id="00000000-4444-4000-8000-000000000004",cwd=str(path),proj="ETC.misc",
        title="제목",first=["대시보드 버튼 하나 추가"],last=["새 창이 안 열립니다."],file="not shared",secret="not shared")
    (state/"convs.json").write_text(json.dumps([record]))
    events=[]
    def ask(system,data,**kw):
        assert "not shared" not in str(data)
        assert kw["model"]=="codex"
        events.append("asked")
        return "ENV.tools"
    monkeypatch.setattr(inbox.tech_help,"_ask",ask)
    def run(cmd,**kw):
        events.append(cmd)
        return SimpleNamespace(stdout="",returncode=0)
    monkeypatch.setattr(inbox.subprocess,"run",run)
    return state,entry,record,events,root


def test_inbox_sorted_only_on_successful_close(history,monkeypatch):
    state,entry,record,events,root=history
    monkeypatch.setattr(server._restore,"describe",lambda n:entry)
    monkeypatch.setattr(server._restore,"record",lambda *a:None)
    monkeypatch.setattr(server,"delete_session",lambda *a:{"status":"refused"})
    server._delete_and_remember("codex_work",False)
    assert "asked" not in events
    monkeypatch.setattr(server,"delete_session",lambda *a:{"status":"deleted"})
    d=server._delete_and_remember("codex_work",True)
    assert d["folder"]=="ENV.tools"
    assert "asked" in events and events[-1][2:]==["fix",record["id"],"ENV.tools"]
    assert Path(entry["path"]).is_dir()


def test_skip_ambiguous_shell_regular_and_excluded(history):
    state,entry,record,events,root=history
    def go(e=entry):
        return inbox.organize(e,root,None,"fake")
    assert not go(dict(entry,shell=True))
    assert not go(dict(entry,path=str(root/"existing")))
    assert not go(dict(entry,agent="claude",session="claude_test"))
    (state/"convs.json").write_text(json.dumps([record,record]))
    assert not go()
    (state/"convs.json").write_text(json.dumps([dict(record,first=["password=secret"])]))
    assert go()=="ETC.misc"
    (state/"convs.json").write_text(json.dumps([record]))
    (state/"overrides.tsv").write_text(record["id"]+"\tDEV.review\n")
    assert go()=="ETC.misc"
    assert not events


def test_unknown_classification_cannot_be_a_command(history,monkeypatch):
    state,entry,record,events,root=history
    monkeypatch.setattr(inbox.tech_help,"_ask",lambda *a,**k:"ENV.tools\n/open")
    assert inbox.organize(entry,root,record["id"],"fake")=="ETC.misc"
    assert not events
    def down(*a,**k):
        raise inbox.tech_help.ChatError("timeout")
    monkeypatch.setattr(inbox.tech_help,"_ask",down)
    assert inbox.organize(entry,root,None,"fake")=="ETC.misc"
