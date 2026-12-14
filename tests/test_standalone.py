"""Public distribution boundaries, private state and first launch."""
from pathlib import Path
import json
import os
import stat
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest
from ctb_dashboard import server

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tools/ctbproj"
SID = "00000000-1111-4000-8000-000000000001"
CID = "00000000-2222-4000-8000-000000000002"


def test_history_in_clean_home_and_local_folder_override(tmp_path):
    root = tmp_path/"private history"
    socket = tmp_path/"socket"
    socket.mkdir(mode=0o700)
    env = dict(PATH=os.environ["PATH"],HOME=str(tmp_path),PYTHONPATH=str(REPO/"src"),
               CTB_HISTORY_DIR=str(root),TMUX_TMPDIR=str(socket),LANG="C.UTF-8")
    def run(*args, check=True):
        return subprocess.run([sys.executable,str(SCRIPT), *args],env=env,timeout=15,check=check,
                              capture_output=True,text=True)
    assert json.loads(run("json").stdout) == {"sections":[]}
    c = tmp_path/".codex/sessions/2026/12/14"
    c.mkdir(parents=True)
    a = tmp_path/".claude/projects/test"
    a.mkdir(parents=True)
    def data(path, *rows):
        path.write_text("".join(json.dumps(r)+"\n" for r in rows))
    data(c/f"rollout-demo-{SID}.jsonl",
         dict(type="session_meta",payload=dict(id=SID,cwd=str(tmp_path),source="cli")),
         dict(type="event_msg",payload=dict(type="user_message",message="기능 개발")),
         dict(type="response_item",payload=dict(type="reasoning",summary="do-not-store")))
    data(a/f"{CID}.jsonl",
         dict(type="user",message=dict(content="차트 생성"),cwd=str(tmp_path)),
         dict(type="user",message=dict(content=[dict(type="tool_result",content="do-not-store")])),
         dict(type="user",message=dict(content="password=do-not-store")))
    run("refresh")
    sections = json.loads(run("json").stdout)["sections"]
    assert {s["key"] for s in sections} == {"DEV.feature","DATA.viz"}
    assert "do-not-store" not in (root/"convs.json").read_text()
    assert stat.S_IMODE((root/"convs.json").stat().st_mode) == 0o600
    assert run("fix",CID,"../../x",check=False).returncode!=0
    assert run("open",";echo",check=False).returncode!=0
    assert run("open","aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",check=False).returncode!=0
    (root/"categories.json").write_text(json.dumps({"MY.docs":"내 문서","../key":"ignored"}))
    run("fix",CID,"MY.docs")
    run("refresh")
    sections=json.loads(run("json").stdout)["sections"]
    assert {s["name"] for s in sections} == {"기능 개발","내 문서"}
    assert not (tmp_path/".local/share/cs").exists()


@pytest.mark.parametrize("binaries,preferred",[(["codex"],"codex"),(["claude"],"claude"),([],"claude")])
def test_first_session_page_works_locally(binaries,preferred,monkeypatch):
    monkeypatch.setattr(server.shutil,"which",lambda cmd: cmd if cmd in binaries else None)
    monkeypatch.setattr(server,"_CONTROL_SECRET","private-example")
    res=TestClient(server.app).get("/")
    assert res.status_code==200
    assert ('data-preferred-agent="'+preferred+'"') in res.text
    assert ('class="no-cli"' in res.text) == (not binaries)
    assert 'id="start-first"' in res.text and "private-example" not in res.text
    assert 'src="https://' not in res.text and 'href="https://fonts.' not in res.text
    assert server.resolve_bind_host("0.0.0.0") == "127.0.0.1"
    assert server.resolve_bind_host(None) == "127.0.0.1"
