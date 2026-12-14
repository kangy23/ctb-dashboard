"""Click a confirmed question without toggling terminal hold or touching a draft."""
from pathlib import Path

import pytest
from live_board import open_board, _session
from ctb_dashboard import choices

SESSION="codex_click"
QUESTIONS=[
    dict(id="a"*24,title="첫 번째 질문",options=["그대로","수정"],time=1797210000000),
    dict(id="b"*24,title="무슨 문제가 있나요?",options=["입력 불가","답변 지연","직접 확인 <img>"],time=1797210001000),
]
LOG="› 요청\n\n? 첫 번째 질문\n  • 그대로\n  • 수정\n\n? 단순 목록\n  • 출력\n\n? 무슨 문제가 있나요?\n  • 입력 불가\n  • 답변 지연\n  • 직접 확인 <img>\n\n› \n\n  작업 화면\n"


def setup(p, name=SESSION, questions=QUESTIONS, status=200):
    p.set_default_timeout(4800)
    p.answers=[]
    p.reply_status=status
    p.ctb_sessions.append(_session(SESSION,state="working"))
    p.ctb_log=LOG
    def feed(r):
        requested=r.request.url.split("/sessions/")[1].split("/")[0]
        turn=dict(id="turn",state="open",answer="",requests=[dict(id="req",text="요청",time=1)],
                  questions=questions if requested==SESSION else [])
        return r.fulfill(json={"items":[],"turns":[turn],"revision":"1"})
    def reply(r):
        assert r.request.headers["x-ctb-secret"]=="test-token"
        p.answers.append((r.request.url.split("/sessions/")[1],r.request.post_data_json))
        r.fulfill(status=p.reply_status,json={"status":"sent","submitted":True,"confirmed":True}
                  if p.reply_status==200 else {"detail":"질문이 바뀌었습니다."})
    p.route("**/api/sessions/*/results**",feed)
    p.route("**/api/sessions/*/answer-choice",reply)
    p.evaluate("n=>window.ctbConsole.open(n)",name)
    p.wait_for_selector(".cr-request")


def test_pick_an_existing_answer_then_confirm_in_the_right_session():
    with open_board() as p:
        setup(p)
        p.wait_for_selector("[data-cq-option]")
        assert p.locator("[data-cq-id]").count()==7
        assert "답할 질문 2" in p.locator(".cq-bar").inner_text()
        p.locator(".con-input").fill("미전송 초안")
        held=p.evaluate("ctbConsole._state.held")
        p.locator("[data-cq-option]").filter(has_text="답변 지연").click()
        assert p.evaluate("ctbConsole._state.held")==held
        assert p.locator(".cq-option[aria-pressed=true]").inner_text().endswith("답변 지연")
        assert not p.answers and not p.locator(".cq-panel img").count()
        p.locator(".cq-send").first.click()
        p.wait_for_selector(".cq-notice:not(:empty)")
        assert p.answers==[(SESSION+"/answer-choice",dict(id="b"*24,option=1))]
        assert "답할 질문 1" in p.locator(".cq-bar").inner_text()
        assert p.locator(".con-input").input_value()=="미전송 초안"
        assert not p.ctb_keys
        assert not any(i.endswith("/prompt") for i in p.ctb_requests)
        p.locator(".cr-mode").click()
        assert p.locator(".cr-form textarea").is_enabled()
        p.locator(".cq-more").click()
        assert p.locator(".cq-title").inner_text()=="첫 번째 질문"
        p.keyboard.press("Escape")
        assert not p.locator("#cr-side").count()
        p.evaluate("ctbConsole.open('claude_beta')")
        assert not p.locator(".cq-bar").is_visible()
        assert not p.locator("#cr-side").count()


@pytest.mark.parametrize("width,height",[(320,570),(390,844),(1440,900)])
def test_tap_and_change_selection_no_default_and_error_keeps_draft(width,height):
    with open_board(touch=True) as p:
        p.set_viewport_size(dict(width=width,height=height))
        setup(p,status=409)
        p.locator(".con-input").fill("다음 작업")
        p.locator(".cq-bar").tap()
        assert p.locator(".cq-card").count()==2
        assert not p.locator(".cq-option[aria-pressed=true]").count()
        assert p.locator(".cq-send").first.is_disabled()
        assert p.locator("#cr-side").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
        assert p.locator(".cq-bar").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
        p.locator(".cq-option").nth(0).tap()
        p.locator(".cq-option").nth(2).tap()
        assert not p.answers
        p.locator(".cq-send").first.tap()
        p.wait_for_selector(".cq-error:not(:empty)")
        assert p.locator(".cq-option").nth(2).get_attribute("aria-pressed")=="true"
        assert p.answers[0][1]["option"]==2
        assert p.locator(".con-input").input_value()=="다음 작업"
        p.locator(".cr-close").tap()
        p.locator(".cr-ask").tap()
        assert p.locator(".cr-form textarea").is_enabled()
        assert not p.ctb_keys


def test_claude_live_chooser_is_independent_of_transcript():
    with open_board() as p:
        text=(Path(__file__).parent/"fixtures/askq_single_unfocused.txt").read_text()
        q=choices.claude_question(text)
        p.route("**/api/sessions/claude_alpha/log**",
                lambda r:r.fulfill(json={"log":text,"cols":155,"hash":"current","chooser":q}))
        setup(p,name="claude_alpha")
        p.locator(".cq-bar").click()
        assert p.locator(".cq-title").inner_text()=="Pick a size?"
        p.locator(".cq-option").last.click()
        p.locator(".cq-send").click()
        p.wait_for_selector(".cq-notice:not(:empty)")
        assert p.answers==[("claude_alpha/answer-choice",dict(id=q["id"],option=1))]
        assert not p.ctb_keys and not p.locator(".cq-bar").is_visible()


@pytest.mark.parametrize("width,height", [(390,500),(390,844),(1440,900)])
def test_resizing_keeps_both_question_controls_reachable(width,height):
    with open_board(touch=width<500) as p:
        p.set_viewport_size(dict(width=width,height=height))
        setup(p)
        p.wait_for_selector(".cq-bar")
        grip=p.locator(".con-grip").bounding_box()
        x,y=grip["x"]+grip["width"]/2,grip["y"]+4
        p.mouse.move(x,y)
        p.mouse.down()
        p.mouse.move(x,0,steps=8)
        p.mouse.up()
        assert p.evaluate("""()=>{
          const ids=['.con-well','.cq-bar','.cr-ask','.con-grip','.con-input'];
          const nodes=ids.map(id=>document.querySelector('#ctb-console '+id));
          return nodes.every((el,i)=>{
            const rect=el.getBoundingClientRect();
            return rect.height>0 && rect.bottom<=window.innerHeight+1 &&
              (!i || nodes[i-1].getBoundingClientRect().bottom<=rect.top+1 &&
                el.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)));
          });
        }""")
        p.locator('.cr-ask').click()
        assert p.locator('.cr-form textarea').is_enabled()
        p.locator('.cq-more').click()
        assert p.locator('.cq-card').count()==2 and not p.answers


@pytest.mark.parametrize('width, trigger',[(1280,'Queued follow-up inputs'),(390,'? 2 questions'),(320,'? 2 question')])
def test_compact_codex_question_queue_click_and_batch(width,trigger):
    with open_board(touch=width<600) as p:
        p.set_viewport_size(dict(width=width,height=670))
        text="› 요청\n\nQueued follow-up inputs\n  "+(trigger if trigger.startswith('?') else '? 2 questions')+"\n\n› \n\n  GPT · 확인\n"
        p.route("**/api/sessions/codex_click/log**",lambda r:r.fulfill(json={"log":text,"cols":90,"hash":"queue"}))
        setup(p)
        p.locator(".con-input").fill("보존할 초안")
        control=p.locator("[data-cq-queue]").filter(has_text=trigger)
        held=p.evaluate("ctbConsole._state.held")
        if width<600:control.tap()
        else:control.click()
        assert p.locator('.cq-card').count()==2
        assert p.evaluate("ctbConsole._state.held")==held
        assert not p.answers and not p.ctb_keys
        p.locator(".cq-card").first.locator(".cq-option").nth(0).click()
        p.locator(".cq-card").last.locator(".cq-option").nth(1).click()
        p.locator(".cq-batch").click()
        p.wait_for_selector(".cq-notice:not(:empty)")
        packet=dict(id="b"*24,option=0,additional=[dict(id="a"*24,option=1)])
        assert p.answers==[(SESSION+"/answer-choice",packet)]
        assert p.locator(".con-input").input_value()=="보존할 초안"
        assert not p.locator("[data-cq-queue]").count()


@pytest.mark.parametrize("width",[320,1280])
def test_resolved_async_questions_can_be_hidden_and_restored_locally(width):
    with open_board(touch=width==320) as p:
        p.set_viewport_size(dict(width=width,height=690))
        setup(p)
        p.locator(".cq-bar").click()
        p.locator(".cq-option").first.click()
        p.locator(".cq-hide").first.click()
        assert p.locator(".cq-card").count()==1
        assert "답할 질문 1" in p.locator(".cq-bar").inner_text()
        assert not p.locator(".cq-batch").is_visible()
        p.locator(".cq-hide").first.click()
        assert not p.locator(".cq-bar").is_visible()
        assert p.locator(".cq-restore").is_visible() and not p.answers
        stored=p.evaluate("localStorage.getItem('ctb.hiddenQuestions.v1.codex_click')")
        assert "질문" not in stored and QUESTIONS[0]["id"] in stored
        p.reload(wait_until="domcontentloaded")
        setup(p)
        p.locator(".cr-history").click()
        p.locator(".cq-more").click()
        p.locator(".cq-restore").click()
        assert p.locator(".cq-card").count()==2
        assert p.locator(".cq-option[aria-pressed=true]").count()==0
        assert not p.answers and not p.ctb_keys and not p.ctb_posted
