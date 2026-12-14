import base64
import csv
import io
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ctb_dashboard import result_feed as feed, server
from ctb_dashboard.answer_source import AnswerError

PNG = b"\x89PNG\r\n\x1a\nexample"
DATA = base64.b64encode(PNG).decode()
URL = "/api/sessions/codex_한글/results"
HEAD = {"X-CTB-Secret":"session-test"}
client = TestClient(server.app)


def msg(content, role="assistant"):
    return {"type":"response_item","payload":{"type":"message","role":role,
            "content":[{"type":"output_text","text":content}]}}


def image(data=DATA):
    return {"type":"response_item","payload":{"type":"custom_tool_call_output",
            "output":[{"type":"input_image","image_url":"data:image/png;base64,"+data}]}}


def append(log, *rows):
    with open(log,"a") as f:
        for row in rows:
            print(json.dumps(row,ensure_ascii=False),file=f)


def create(root,name,body=b"a,b\n1,2\n"):
    path=root/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(body)
    os.utime(path,(time.time()-1,time.time()-1))
    return path


@pytest.fixture
def project(tmp_path,monkeypatch):
    folder=tmp_path/"work"
    folder.mkdir()
    log=tmp_path/"active.jsonl"
    append(log,{"type":"session_meta","payload":{"cwd":str(folder)}})
    monkeypatch.setattr(feed,"transcripts",lambda name: [str(log)] if name=="codex_한글" else [])
    monkeypatch.setattr(server,"_CONTROL_SECRET","session-test")
    return folder,log


def items():
    r=client.get(URL,headers=HEAD)
    assert r.status_code==200
    assert r.headers["cache-control"]=="no-store"
    return r.json()["items"]


def test_feed_requires_authentication(project):
    assert client.get(URL).status_code==403
    assert client.get(URL+"/abcd").status_code==403
    assert client.get(URL.replace("codex_한글","shell"),headers=HEAD).status_code==404


def test_result_identity_incremental_and_private(project):
    cwd,log=project
    append(log,msg("[파일](untouched.csv)",role="user"),msg("내부",role="developer"),
           image(),image(),msg("제목\n| 항목 | 점수 |\n| --- | ---: |\n| 폭 | 70 |"))
    create(cwd,"untouched.csv")
    pics,table=items()
    assert (pics["kind"],table["kind"])==("image","table")
    assert "payload" not in pics and "path" not in pics
    assert client.get(URL+"/"+pics["id"],headers=HEAD).content==PNG
    assert client.get(URL+"/"+table["id"],headers=HEAD).json()["rows"]==[["항목","점수"],["폭","70"]]
    assert client.get(URL.replace("한글","another")+"/"+pics["id"],headers=HEAD).status_code==404
    old=client.get(URL,headers=HEAD).json()["revision"]
    assert client.get(URL+"?since="+old,headers=HEAD).status_code==204
    with log.open("a") as out:out.write(json.dumps(image(base64.b64encode(PNG+b"2").decode())))
    assert len(items())==2
    with log.open("a") as out:out.write("\n")
    assert len(items())==3
    assert client.get(URL+"?since="+old,headers=HEAD).status_code==200
    log.write_text("{}\n")
    assert not items()


def test_results_links_only_under_project_without_traversal(project):
    cwd,log=project
    out=create(cwd.parent,"private.csv")
    (cwd/"jump.csv").symlink_to(out)
    (cwd/"nested").symlink_to(cwd.parent,target_is_directory=True)
    os.link(out,cwd/"hardlink.csv")
    create(cwd,".hidden.csv")
    append(log,msg(" ".join("[안됨]("+p+")" for p in [str(out),"../private.csv","jump.csv",
               ".hidden.csv","nested/private.csv","hardlink.csv","https://example.com/file.csv"])))
    assert items()==[]
    path=create(cwd,"sub/한글 자료.csv","첫째,둘째\n가,\"나,다\"\n<script>,42\n".encode("utf-8-sig"))
    append(log,msg("[표]("+str(path)+")"))
    card=items()[0]
    res=client.get(URL+"/"+card["id"],headers=HEAD)
    assert res.json()["rows"][1]==["가","나,다"]
    assert res.headers["x-content-type-options"]=="nosniff"
    assert str(cwd) not in str(card)
    attach=client.get(URL+"/"+card["id"]+"?download=true",headers=HEAD)
    assert "attachment" in attach.headers["content-disposition"]
    assert attach.content==path.read_bytes()
    path.unlink()
    path.symlink_to(out)
    assert client.get(URL+"/"+card["id"],headers=HEAD).status_code==404
    assert not items()


def test_created_without_file_link_and_rewritten(project):
    root,log=project
    append(log,{"type":"response_item","payload":{"type":"custom_tool_call","name":"exec",
           "input":"table.to_csv('out/live.csv')"}})
    assert not items()
    create(root,"out/live.csv")
    a=items()[0]
    create(root,"out/live.csv",b"value\nnew\n")
    b=items()[0]
    assert a["id"]!=b["id"]
    assert client.get(URL+"/"+a["id"],headers=HEAD).status_code==404
    assert client.get(URL+"/"+b["id"],headers=HEAD).json()["rows"][-1]==["new"]


def test_claude_image_tool_markdown_and_tsv(project):
    cwd,log=project
    pic={"type":"image","source":{"type":"base64","media_type":"image/png","data":DATA}}
    append(log,{"type":"user","message":{"content":[pic]}})
    assert not items()
    append(log,{"type":"user","message":{"content":[{"type":"tool_result","content":[pic]}]}},
           {"type":"assistant","cwd":str(cwd),"message":{"content":[{"type":"text",
            "text":"| A | B |\n| --- | --- |\n| x | y |\n\n[자료](out.tsv)"}]}})
    create(cwd,"out.tsv","가\t나\n1\t2\n".encode("cp949"))
    a=items()
    assert [x["kind"] for x in a]==["image","table","table"]
    assert client.get(URL+"/"+a[-1]["id"],headers=HEAD).json()["rows"][0]==["가","나"]


def test_appserver_unique_name_and_cwd(tmp_path):
    sid="11111111-2222-3333-4444-555555555555"
    f=create(tmp_path,"sessions/2026/12/14/rollout-t-"+sid+".jsonl")
    with sqlite3.connect(tmp_path/"state_5.sqlite") as db:
        db.execute("create table threads(id text,rollout_path text,cwd text,name text,archived int)")
        db.execute("insert into threads values (?,?,?,?,0)",(sid,str(f),"/work","테스트 중입니다"))
        db.commit()
        assert feed._state_file(tmp_path,"codex_x","/work","⠴ 테스트 중입니다 | work")==[str(f)]
        assert feed._state_file(tmp_path,"codex_x","/else","테스트 중입니다")==[]
        db.execute("insert into threads values (?,?,?,?,0)",(sid,str(f),"/work","테스트 중입니다"))
        db.commit()
        assert feed._state_file(tmp_path,"codex_x","/work","테스트 중입니다")==[]


def test_limit_tables_and_handle_escaped_separator():
    assert feed._grid([["x"]]*2000)["limited"]
    assert len(feed._grid([["x"]*180])["rows"][0])==feed.MAX_COLS
    assert feed._split(r"|a\|b|c|")==["a|b","c"]
    assert not list(feed._tables("no table\n---\nonly some text"))


def test_variable_destinations_only_and_recheck_writes(project):
    root,log=project
    def tool(code):
        return {"type":"response_item","payload":{"type":"custom_tool_call",
                "name":"exec","input":code}}
    append(log,tool("OUT = ROOT / 'reports'\nARCHIVE = Path('새 결과')"),
           tool("a.to_csv(OUT / '효과 값.csv')\nopen('read.tsv','r')\nopen('표.tsv','w')"),
           tool("fig.savefig(str(OUT/'figure.png'))\nframe.to_csv(ARCHIVE / name)\nsave(data, '두 번째.csv')"))
    assert not items()
    wrong=create(root,"효과 값.csv",b"wrong\nwrong\n")
    create(root,"reports/효과 값.csv",b"a,b\n1,2\n")
    create(root,"reports/figure.png",PNG)
    create(root,"표.tsv")
    create(root,"read.tsv")
    create(root,"새 결과/두 번째.csv")
    create(root,"reports/unrelated.csv")
    got=items()
    assert sorted(x["title"] for x in got)==sorted(["효과 값.csv","figure.png","표.tsv","두 번째.csv"])
    card=next(x for x in got if x["title"]=="효과 값.csv")
    assert client.get(URL+"/"+card["id"],headers=HEAD).json()["rows"][1]==["1","2"]


def test_excel_first_visible_sheet_and_limits():
    openpyxl=pytest.importorskip("openpyxl")
    blob=io.BytesIO()
    wb=openpyxl.Workbook()
    wb.active.sheet_state="hidden"
    active=wb.create_sheet("공개")
    active.append(["이름","값"])
    active.append(["가",54])
    wb.save(blob)
    grid=feed._table(blob.getvalue(),"xlsx")
    assert grid["sheet"]=="공개"
    assert grid["rows"]==[["이름","값"],["가","54"]]
    with pytest.raises(AnswerError) as exc:
        feed._table(b"a"*(feed.MAX_TABLE+1),"csv")
    assert exc.value.status==413
