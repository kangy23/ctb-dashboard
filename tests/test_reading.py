"""Human messages are separate even when the agent returns one shared answer."""
import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ctb_dashboard import reading, result_feed, server, tech_help


PATH = "/api/sessions/codex_demo"
HEAD = {"X-CTB-Secret": "read-test"}
RESULT = PATH + "/results?reading=true"
ASK = PATH + "/result-question"


@pytest.fixture
def board(tmp_path, monkeypatch):
    log = tmp_path / "demo.jsonl"
    log.touch()
    monkeypatch.setattr(server, "_CONTROL_SECRET", "read-test")
    monkeypatch.setattr(result_feed, "transcripts", lambda name: [str(log)] if name == "codex_demo" else [])
    return TestClient(server.app), log


def append(log, *rows):
    with log.open("a") as out:
        for row in rows:
            row.setdefault("timestamp", "2026-12-10T01:02:03Z")
            print(json.dumps(row, ensure_ascii=False), file=out)


def event(kind, **kwargs):
    return {"type": "event_msg", "payload": {"type": kind, **kwargs}}


def user(text):
    return event("item_completed", item={"type": "UserMessage", "content": [{"type":"text","text":text}]})


def message(text, phase="final_answer", role="assistant"):
    return {"type":"response_item","payload":{"type":"message", "role":role, "phase":phase,
            "content":[{"type":"output_text","text":text}]}}


def claude(text, kind="user", stop=None, **kw):
    return {"type":kind, "message":{"role":kind, "content":text,"stop_reason":stop}, **kw}


def read(client):
    res = client.get(RESULT, headers=HEAD)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    return res.json()


def test_reader_is_opt_in_authenticated_and_session_bound(board):
    client, log = board
    append(log, user("질문"), message("답변"))
    assert client.get(RESULT).status_code == 403
    assert "turns" not in client.get(PATH + "/results", headers=HEAD).json()
    assert client.get(RESULT.replace("codex_demo","shell"),headers=HEAD).status_code == 404
    assert client.get(RESULT.replace("codex_demo","codex_other"),headers=HEAD).json()["turns"] == []
    assert read(client)["turns"][0]["answer"] == "답변"


def test_steering_requests_and_final_only(board):
    client, log = board
    append(log, event("task_started",turn_id="a"), message("hidden",role="developer"),
           message("hidden",role="user"), user("첫 번째 요청"), message("hidden",phase="commentary"),
           message("hidden",phase="analysis"), user("추가 요청"), user("추가 요청"))
    d = read(client)
    group, = d["turns"]
    assert group["state"] == "open" and not group["answer"]
    assert [r["text"] for r in group["requests"]] == ["첫 번째 요청","추가 요청","추가 요청"]
    assert len({r["id"] for r in group["requests"]}) == 3
    assert all(r["time"] > 0 for r in group["requests"])
    assert "hidden" not in str(d)
    prior = RESULT+"&since="+d["revision"]
    assert client.get(prior,headers=HEAD).status_code == 204
    answer = "**결과**\n\n항목|값\n---|---\n폭|100"
    append(log, message(answer), event("task_complete"), event("task_started",turn_id="b"),
           event("user_message",message="다른 요청"))
    res = client.get(prior,headers=HEAD)
    assert res.status_code == 200
    a,b = res.json()["turns"]
    assert a["state"] == "answered" and a["answer"] == answer and "<table>" in a["html"]
    assert res.json()["items"][0]["turn"] == a["id"] == group["id"]
    assert b["state"] == "open" and b["requests"][0]["text"] == "다른 요청"
    assert b["id"] != a["id"]


def test_claude_ignores_tools_progress_and_meta(board):
    client, log = board
    append(log, claude("hidden",isSidechain=True), claude("hidden",isMeta=True),
           claude("hidden",isCompactSummary=True), claude("<task-notification>hidden"),
           claude([{"type":"tool_result","content":"hidden"}]),
           claude("<command-name>hidden"), claude("실제\n질문"),
           claude("hidden","assistant","tool_use"), claude("hidden","assistant","end_turn",isSidechain=True),
           claude([{"type":"thinking","thinking":"hidden"}],"assistant","end_turn"),
           claude([{"type":"text","text":"**최종 답변**"}],"assistant","end_turn"))
    data = read(client)
    group, = data["turns"]
    assert group["answer"] == "**최종 답변**"
    assert group["requests"][0]["text"] == "실제\n질문"
    assert len(group["requests"]) == 1 and "hidden" not in str(data)


def test_abort_and_interruption_do_not_disguise_progress_as_a_result(board):
    client, log = board
    append(log, user("멈춘 작업"), message("partial",None), event("turn_aborted"),
           user("다음 작업"), message("progress","commentary"), event("task_complete", last_agent_message="progress"),
           user("예전 버전"), message("구버전 답변",None), event("task_complete"),
           claude("claude 요청"), claude("[Request interrupted by user]"))
    a,b,c,d = read(client)["turns"]
    assert [t["state"] for t in (a,b,c,d)] == ["stopped","unknown","answered","stopped"]
    assert not a["answer"] and not b["answer"] and c["answer"] == "구버전 답변"


def test_replaced_log_and_partial_row(board):
    client, log = board
    append(log,user("old"))
    with log.open("a") as f:
        f.write(json.dumps(message("결과")))
    assert not read(client)["turns"][0]["answer"]
    with log.open("a") as f:
        f.write("\n")
    assert read(client)["turns"][0]["answer"] == "결과"
    log.write_text("{}\n")
    assert read(client)["turns"] == []


def test_answer_markup_is_sanitized_and_wrappers_are_not_requests(board):
    client, log = board
    append(log,user("<environment_context>hidden"),user("# AGENTS.md instructions for hidden"),
           user("실제 요청"),message("<script>alert(1)</script><img onerror=alert(1)>[x](javascript:alert)"))
    a, = read(client)["turns"]
    assert len(a["requests"]) == 1
    assert not any(w in a["html"] for w in ("<script", "<img", "javascript:", "onerror"))


def test_subagent_and_ambiguous_rollouts_not_merged(board,monkeypatch):
    client, log = board
    other = log.with_name("second.jsonl")
    append(log,user("원래 요청"))
    append(other,{"type":"session_meta","payload":{"source":{"subagent":{}}}},user("다른 요청"))
    monkeypatch.setattr(result_feed,"transcripts",lambda name:[str(other),str(log)])
    assert len(read(client)["turns"]) == 1
    other.write_text("{}\n")
    append(other,user("다른 요청"))
    assert read(client)["turns"] == []


def test_bounds(monkeypatch):
    monkeypatch.setattr(reading,"MAX_REQUESTS",4)
    c = reading.Conversation()
    for i in range(10):
        c.record(user(str(i)),str(i),i)
    assert [q["text"] for q in c.public()[0]["requests"]] == ["6","7","8","9"]
    for i in range(10,23):
        c.record(message(str(i)),str(i),i)
        c.record(user(str(i)),str(i),i)
    assert len(c.public()) == 4 and c.public()[-1]["requests"][-1]["text"] == "22"


def test_shell_wrapped_codex_requires_one_child_and_same_project(monkeypatch):
    src = result_feed.source
    monkeypatch.setattr(src,"pane_of",lambda name:("%34",23))
    monkeypatch.setattr(src,"descendants",lambda pid:[23,24])
    monkeypatch.setattr(src,"_comm",lambda pid,root:"codex" if pid==24 else "bash")
    monkeypatch.setattr(os,"readlink",lambda path:"/project")
    assert result_feed._codex_frontend("codex_demo","bash","/project")
    assert not result_feed._codex_frontend("codex_demo","bash","/another")
    monkeypatch.setattr(src,"_comm",lambda pid,root:"codex")
    assert not result_feed._codex_frontend("codex_demo","bash","/project")


BODY = {"question":"이 값이 왜 달라?", "selected_request":"두 값을 비교해 줘",
        "selected_answer":"원본은 15, 보정본은 18입니다.", "history":[{"question":"이전 질문","answer":"이전 답"}]}


def test_followup_sends_only_explicit_preview_and_history(board,monkeypatch):
    client, log = board
    append(log,user("PRIVATE-PROMPT"),message("PRIVATE-ANSWER"))
    calls = []
    def fake(argv,**kw):
        assert argv[argv.index("--tools")+1] == ""
        assert "--no-session-persistence" in argv
        assert "--strict-mcp-config" in argv
        assert "PRIVATE-" not in kw["input"] and "codex_demo" not in kw["input"]
        calls.append(json.loads(kw["input"]))
        return SimpleNamespace(returncode=0, stdout="설명")
    monkeypatch.setattr(tech_help.subprocess,"run",fake)
    assert client.post(ASK,json=BODY).status_code == 403
    assert not calls
    assert client.post(ASK,headers=HEAD,json=BODY).json() == {"answer":"설명"}
    assert calls == [dict(question=BODY["question"],previous=BODY["history"],
                          selected_request=BODY["selected_request"],selected_answer=BODY["selected_answer"])]


@pytest.mark.parametrize("bad",[{"selected_answer":" "},{"question":""},{"selected_request":"a"*8001},
                               {"selected_answer":"a"*40001},{"history":BODY["history"]*7}])
def test_followup_rejects_bad_input(board,bad):
    assert board[0].post(ASK,headers=HEAD,json=BODY|bad).status_code == 422


def test_failed_followup_is_not_reposted_to_the_session(board,monkeypatch):
    def fail(*args):
        raise tech_help.ChatError("연결 실패")
    monkeypatch.setattr(tech_help,"explain",fail)
    res=board[0].post(ASK,headers=HEAD,json=BODY)
    assert res.status_code == 502 and res.json() == {"detail":"연결 실패"}

@pytest.mark.parametrize("name,kind",[("codex_test","codex"),("claude_한글","claude")])
def test_result_requires_exact_tmux_target(monkeypatch,name,kind):
    targets = []
    def resolve(target):
        targets.append(target)
        return ["a.jsonl"]
    monkeypatch.setattr(result_feed.source,"claude_transcript" if kind=="claude" else "codex_rollouts",resolve)
    assert result_feed.transcripts(name)==["a.jsonl"]
    assert targets==["="+name+":"]


def test_pending_question_has_only_explicit_excerpt(board, monkeypatch):
    client, _ = board
    sent = []
    monkeypatch.setattr(tech_help, "_ask", lambda system, data: sent.append(data) or "답변")
    body = dict(question="어디를 보면 돼?", context="request", selected_request="진행 중인 요청",
                selected_answer="", selected_excerpt="직접 고른 중간 결과")
    assert client.post(ASK, headers=HEAD, json=body).status_code == 200
    assert sent == [dict(question=body["question"], selected_request=body["selected_request"],
                         selected_excerpt=body["selected_excerpt"], previous=[])]
    for patch in ({"selected_request":""}, {"selected_excerpt":"x"*8001}, {"selected_answer":"중간 내용"}):
        assert client.post(ASK, headers=HEAD, json=body|patch).status_code==422
    assert len(sent)==1
