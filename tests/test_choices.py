"""Only a real unresolved user question can be answered from the dashboard."""
from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from fastapi.testclient import TestClient
from ctb_dashboard import choices, result_feed, server, tech_help
from ctb_dashboard.state_detector import SessionState

API = "/api/sessions/"
PATH = API+"codex_demo/answer-choice"
HEAD = {"X-CTB-Secret":"test"}
TITLE = "어떻게 할까요?"
OPTIONS = ["이대로 계속", "여기서 멈춰요"]
EMPTY = "\n› \x1b[2mAsk Codex to do anything\x1b[0m\n\n  GPT · 작업\n  ? for shortcuts\n"


def fixture(name):
    return (Path(__file__).parent/"fixtures"/(name+".txt")).read_text()


def call(questions=None, name="request_user_input_async"):
    q = questions if questions is not None else [dict(title=TITLE, options=OPTIONS)]
    return dict(type="response_item",payload=dict(type="function_call",name=name,
                status="completed",call_id="one",arguments=json.dumps({"questions":q})))


def ack(delivered=True):
    return dict(type="response_item",payload=dict(type="function_call_output",
                call_id="one",output=json.dumps({"accepted":delivered})))


def event(kind,**body):
    return dict(type="event_msg",payload=dict(type=kind,**body))


def user(msg):
    return event("item_completed",item={"type":"UserMessage","content":[{"text":msg,"type":"text"}]})


def append(log,*rows):
    with log.open('a') as stream:
        for row in rows:
            print(json.dumps(row,ensure_ascii=False),file=stream)


@pytest.fixture
def board(tmp_path, monkeypatch):
    log = tmp_path/"questions.jsonl"
    append(log, event("task_started",turn_id="first"),user("새 요청"))
    monkeypatch.setattr(server, "_CONTROL_SECRET", "test")
    monkeypatch.setattr(result_feed,"transcripts",lambda name:[str(log)] if name=="codex_demo" else [])
    monkeypatch.setattr(server,"_recent_choice",{})
    monkeypatch.setattr(server,"_answering",set())
    monkeypatch.setattr(server,"_SEND_CONFIRM_DELAY",0)
    monkeypatch.setattr(server,"session_exists",lambda n:True)
    monkeypatch.setattr(server,"_inspect_input",lambda n:tech_help.InputStatus("%8","ready"))
    monkeypatch.setattr(server,"pane_command",lambda n:n.split("_")[0])
    monkeypatch.setattr(server,"pane_has_codex",lambda n:n.startswith("codex_"))
    monkeypatch.setattr(server,"pane_has_claude",lambda n:n.startswith("claude_"))
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *a:EMPTY)
    state = SimpleNamespace(screen=EMPTY,state=SessionState.WORKING)
    state.get_screen_content = lambda *a,**kw:state.screen
    state.get_state = lambda *a:state.state
    state.invalidate = lambda n:None
    monkeypatch.setattr(server,"_state_analyzer",state)
    calls = []
    monkeypatch.setattr(server,"send_prompt",lambda *args:calls.append(args) or True)
    monkeypatch.setattr(server,"send_free_text",lambda *args:calls.append(args) or True)
    return TestClient(server.app),log,state,calls


def get_questions():
    return result_feed.reading("codex_demo")[1][-1].get("questions",[])


def test_questions_are_user_facing_confirmed_structured_calls_only(board):
    client,log,*_ = board
    append(log,call(name="execute"),ack(),call(),ack(False),call([dict(title="no option")]),ack())
    assert not get_questions()
    append(log,call([dict(title=TITLE,options=OPTIONS,hidden="PRIVATE"),
                     dict(title="어떤 색?",options=["초록","파랑"])]))
    assert not get_questions()
    append(log,ack(),user("다른 요청"),user("아직 답하지 않았어요"))
    q = get_questions()
    assert len(q)==2 and q[0]["title"]==TITLE
    assert q[0]["options"]==OPTIONS and set(q[0])=={"id","title","options","time"}
    assert "PRIVATE" not in str(q)
    assert client.get(API+"codex_demo/results?reading=true").status_code==403
    res = client.get(API+"codex_demo/results?reading=true",headers=HEAD).json()
    assert res["turns"][-1]["questions"]==q
    append(log,user(choices.reply_text(q[0],OPTIONS[1])))
    assert get_questions()==q[1:]
    append(log,event("turn_aborted"))
    assert not get_questions()


def test_new_turn_and_reissued_questions(board):
    client,log,*_ = board
    append(log,call(),ack())
    q, = get_questions()
    append(log,call(),ack())
    again, = get_questions()
    assert again["id"]!=q["id"]
    append(log,event("task_complete",last_agent_message="완료"))
    assert get_questions()==[again]
    append(log,event("task_started",turn_id="next"),user("다른 일"))
    assert not get_questions()


@pytest.mark.parametrize("value",["", "› 1. Yes\n", EMPTY.replace("\x1b[2m",""),
                                  EMPTY.replace("Ask","Ask\x1b[0mtyped"),
                                  EMPTY.replace("› ","› 초안 "), EMPTY.replace("\x1b[2m","\x1b[38;2;11;12;13m"),
                                  EMPTY.replace("\n\n","\n  메모\n\n")])
def test_choices_never_append_to_ambiguous_terminal_input(value):
    assert not choices.codex_box_empty(value)


def test_codex_choice_only_goes_to_the_same_live_question_once(board):
    client,log,_,calls=board
    append(log,call(),ack())
    q,=get_questions()
    packet={"id":q["id"],"option":1}
    assert client.post(PATH,json=packet).status_code==403
    assert client.post(PATH,json=dict(packet,option=-1),headers=HEAD).status_code==422
    assert client.post(PATH,json=dict(packet,option=2),headers=HEAD).status_code==409
    assert client.post(PATH.replace("_demo","_other"),json=packet,headers=HEAD).status_code==409
    assert not calls
    res=client.post(PATH,json=packet,headers=HEAD)
    assert res.status_code==200 and res.json()["submitted"]
    assert calls==[("codex_demo",choices.reply_text(q,OPTIONS[1]))]
    assert client.post(PATH,json=packet,headers=HEAD).status_code==409
    assert len(calls)==1
    append(log,user(calls[0][1]))
    assert not get_questions()


def test_refuse_agent_change_stale_click_or_terminal_draft(board, monkeypatch):
    client,log,_,calls=board
    append(log,call(),ack())
    q,=get_questions()
    packet={"id":q["id"],"option":1}
    monkeypatch.setattr(server,"pane_has_codex",lambda name:False)
    assert client.post(PATH,json=packet,headers=HEAD).status_code==409
    monkeypatch.setattr(server,"pane_has_codex",lambda name:True)
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *a:EMPTY.replace("\x1b[2m",""))
    assert client.post(PATH,json=packet,headers=HEAD).status_code==409
    monkeypatch.setattr(server._answer_source,"_tmux",lambda *a:EMPTY)
    append(log,event("turn_aborted"))
    assert client.post(PATH,json=packet,headers=HEAD).status_code==409
    assert not calls


def test_claude_chooser_single_only_without_typing(board):
    client,log,state,calls=board
    state.state=SessionState.WAITING_INPUT
    sample=fixture("askq_single_unfocused")
    q=choices.claude_question(sample)
    assert q["options"]==["Small","Large"] and q["title"]=="Pick a size?"
    assert choices.claude_question(fixture("askq_single_focused_empty"))==q
    assert not choices.claude_question(fixture("askq_multiselect"))
    assert not choices.claude_question(fixture("askq_single_focused_text"))
    assert not choices.claude_question(sample+"\n❯ next prompt")
    assert not choices.claude_question("Run tool?\n  1. Yes\n  2. No\nEnter to confirm")
    url=API+"claude_demo/answer-choice"
    data={"id":q["id"],"option":0}
    state.screen=sample.replace("Small","New")
    assert client.post(url,json=data,headers=HEAD).status_code==409
    assert not calls
    state.screen=sample
    assert client.post(url,json=data,headers=HEAD).status_code==200
    assert calls==[("claude_demo","Small",3,False)]


def test_a_reply_after_completion_leaves_other_answers_available(board):
    _,log,_,_=board
    append(log,call([dict(title=TITLE,options=OPTIONS),dict(title="색상",options=["초록","회색"])]),ack())
    first,second=get_questions()
    append(log,event("task_complete",last_agent_message="완료"),event("task_started",turn_id="second"),
           user(choices.reply_text(first,OPTIONS[0])))
    assert get_questions()==[second]
    append(log,user("회색"))
    assert not get_questions()


def test_batch_rechecks_all_ids_one_paste_and_clears_matching_replies(board):
    client, log, _, calls=board
    append(log,call([dict(title=TITLE,options=OPTIONS),dict(title="두 번째 질문",options=["바다","모래"])]),ack())
    a,b=get_questions()
    packet=dict(id=a["id"],option=1,additional=[dict(id=b["id"],option=0)])
    invalid=dict(packet,additional=[dict(id="f"*24,option=0)])
    duplicate=dict(packet,additional=[dict(id=a["id"],option=0)])
    assert client.post(PATH,json=invalid,headers=HEAD).status_code==409
    assert client.post(PATH,json=duplicate,headers=HEAD).status_code==422
    assert not calls
    assert client.post(PATH,json=packet,headers=HEAD).status_code==200
    assert len(calls)==1 and calls[0][1]==choices.reply_text(a,OPTIONS[1])+"\n"+choices.reply_text(b,"바다")
    assert client.post(PATH,json=packet["additional"][0],headers=HEAD).status_code==409
    append(log,user(calls[0][1]))
    assert not get_questions()
