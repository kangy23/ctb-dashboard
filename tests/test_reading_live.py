"""Browser checks for the reading strip and the non-terminal question panel."""
from urllib.parse import urlparse, parse_qs

import pytest

from ctb_dashboard.answer_source import render_html
from live_board import open_board


def turn(key, prompts, answer=""):
    return dict(id=key, state="answered" if answer else "open", answer=answer,
                html=render_html(answer) if answer else "",
                requests=[dict(id=key+str(i),text=p,time=1797210000000+i*60000)
                          for i,p in enumerate(prompts)])


RULE = "─"*70
ALPHA = [
    turn("a",["첫 번째 요청\n표로 보여 줘"],"첫 번째 결과입니다.\n\n값|개수\n---|---\n가로|17"),
    turn("b",["두 번째 요청"],"두 번째 결과입니다. **수정 완료**"),
]
BETA = [turn("c",["별도 세션 요청"],"이 탭의 결과")]
LOG = "\n".join(["❯ 첫 번째 요청","  표로 보여 줘","", "● Read(image.png)", "  ⎿ 도구 출력",
                 *["진행 중간 기록 %d"%i for i in range(60)], "● 첫 번째 결과입니다.", "",
                 "값|개수","---|---","가로|17","✻ Worked for 20s","", "❯ 두 번째 요청", "",
                 *["다음 진행 %d"%i for i in range(68)],"● 두 번째 결과입니다. 수정 완료","✻ Worked for 1m",
                 RULE,"❯ 입력 도중인 초안",RULE,"  안내"])


def mock(p, turns=None, log=LOG, name="claude_alpha", items=None):
    p.set_default_timeout(5700)
    p.ctb_log = log
    p.packets = []
    p.pending = []
    p.read_turns = {name:turns if turns is not None else list(ALPHA), "claude_beta":list(BETA)}
    p.version = 1
    p.status = 200
    p.items = items or []
    def feed(route):
        u = urlparse(route.request.url)
        who = u.path.split("/")[3]
        assert route.request.headers.get("x-ctb-secret") == "test-token"
        if u.path.endswith("/results"):
            assert parse_qs(u.query)["reading"] == ["true"]
            if p.status != 200:
                return route.fulfill(status=p.status,json={"detail":"no transcript"})
            if parse_qs(u.query).get("since") == [str(p.version)]:
                return route.fulfill(status=204)
            return route.fulfill(json={"items":p.items,"turns":p.read_turns[who],"revision":str(p.version)})
        return route.fulfill(json={"rows":[["열","값"],["가로",17]]})
    def ask(route):
        assert route.request.headers.get("x-ctb-secret") == "test-token"
        data = route.request.post_data_json
        p.packets.append(data)
        if data["question"]=="대기":
            p.pending.append(route)
        elif data["question"]=="실패":
            route.fulfill(status=502,json={"detail":"잠시 뒤 다시 시도하세요"})
        else:
            route.fulfill(json={"answer":"설명 <img src=x onerror=bad()>"})
    p.route("**/api/sessions/*/results**",feed)
    p.route("**/api/sessions/*/result-question",ask)
    p.evaluate("s=>window.ctbConsole.open(s)",name)
    p.wait_for_selector(".con-well [data-line]")
    if p.read_turns[name]:
        p.wait_for_function("n=>document.querySelector('.cr-history b').textContent===String(n)",
                            arg=sum(len(t["requests"]) for t in p.read_turns[name]))


def test_request_follows_reading_does_not_jump_or_modify_the_draft():
    with open_board() as p:
        mock(p)
        main = p.locator(".con-input")
        main.fill("작성 중인 다음 요청")
        assert "두 번째 요청" in p.locator(".cr-request").inner_text()
        p.locator(".con-well").evaluate("e=>e.scrollTop=350")
        p.wait_for_function("document.querySelector('.cr-request').innerText.includes('첫 번째 요청')")
        before = p.locator(".con-well").evaluate("e=>e.scrollTop")
        p.locator(".cr-request").click()
        assert p.locator(".cr-text").inner_text() == "첫 번째 요청\n표로 보여 줘"
        p.keyboard.press("Escape")
        assert not p.locator("#cr-prompt").is_visible()
        assert p.locator(".con-well").evaluate("e=>e.scrollTop") == before
        assert main.input_value() == "작성 중인 다음 요청"
        assert p.locator('[data-reading=answer]').count() >= 3
        assert p.locator('[data-reading=request]').count() == 2
        assert p.locator('[data-reading=answer]').filter(has_text="도구 출력").count() == 0
        p.locator(".cr-toggle").click()
        assert p.locator("#cr-answer table").count() == 1
        assert "도구 출력" not in p.locator("#cr-answer").inner_text()
        p.locator(".cr-next").click()
        assert p.locator(".cr-page strong").inner_text() == "수정 완료"
        p.wait_for_function("document.querySelector('.cr-request').innerText.includes('두 번째 요청')")
        p.locator(".cr-toggle").click()
        assert p.locator(".con-well").evaluate("e=>e.scrollTop") == before
        assert main.input_value() == "작성 중인 다음 요청"
        assert not p.ctb_keys


def test_active_and_inactive_working_tabs_are_gray_then_return_to_color():
    with open_board() as p:
        mock(p)
        alpha=p.locator('.con-chip[data-switch-session=claude_alpha]')
        beta=p.locator('.con-chip[data-switch-session=claude_beta]')
        def colors(el):
            return el.evaluate("e=>{let s=getComputedStyle(e);return [s.filter,s.backgroundColor,s.opacity,s.boxShadow]}")
        shade = colors(alpha)
        assert shade[0] == "grayscale(1)" and shade[2]=="1" and "2px" in shade[3]
        assert colors(beta)[0]=="none"
        p.evaluate("""() => {
            window.ctbSessionAll.find(x=>x.name==='claude_beta').state='working';
            window.dispatchEvent(new Event('ctb:sessions'));
        }""")
        assert colors(beta)[:3] == shade[:3]
        p.evaluate("""() => {
            window.ctbSessionAll.find(x=>x.name==='claude_alpha').state='waiting';
            window.dispatchEvent(new Event('ctb:sessions'));
        }""")
        assert colors(alpha)[0] == "none" and colors(alpha)[1] != shade[1]


def test_multiple_requests_in_one_live_turn_sort_and_selection():
    with open_board() as p:
        turns = ALPHA + [turn("d",["추가 1","추가 2","추가 3"])]
        mock(p,turns)
        p.locator(".cr-history").click()
        assert p.locator(".cr-entry").count()==5
        assert p.locator(".cr-snippet").first.inner_text()=="추가 3"
        p.locator('[data-filter=running]').click()
        assert p.locator(".cr-snippet").all_inner_texts()==["추가 3","추가 2","추가 1"]
        p.locator(".cr-order button").click()
        assert p.locator(".cr-snippet").first.inner_text()=="추가 1"
        p.locator('[data-filter=answered]').click()
        assert p.locator(".cr-entry").count()==2
        p.locator(".cr-entry").first.click()
        assert p.locator(".cr-text").inner_text()=="첫 번째 요청\n표로 보여 줘"
        assert p.locator("#cr-answer").is_visible()
        assert p.locator(".cr-page table").is_visible()
        assert not p.locator("#cr-side").count()


@pytest.mark.parametrize("width,height,theme",[(320,570,"parchment"),(390,844,"dark"),(600,365,"light"),(1120,777,"light")])
def test_fit_short_and_narrow_screens(width,height,theme):
    with open_board(theme=theme,touch=width<=600) as p:
        p.set_viewport_size(dict(width=width,height=height))
        text = "긴 요청 <img src=x onerror=bad()>\n"*55
        mock(p,[turn("a",[text],"선택한 결과")])
        p.wait_for_function("document.querySelector('.cr-request span').textContent.includes('긴 요청')")
        assert p.locator(".cr-dock").evaluate("e=>e.scrollWidth<=e.clientWidth+1 && e.clientHeight<=36")
        assert p.locator(".cr-request").evaluate("e=>getComputedStyle(e).backgroundColor===getComputedStyle(e.closest('#ctb-console')).getPropertyValue('--con-copybar').trim() || getComputedStyle(e).backgroundColor!==getComputedStyle(e.nextElementSibling).backgroundColor")
        p.locator(".cr-request").click()
        assert p.locator(".cr-text").evaluate("e=>e.scrollHeight>e.clientHeight") and not p.locator(".cr-text img").count()
        p.locator(".cr-ask").click()
        assert p.locator("#cr-side").evaluate("e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1")
        p.locator(".cr-close").click()
        p.locator(".cr-toggle").click()
        assert "선택한 결과" in p.locator(".cr-page").inner_text()


def test_question_ime_history_selected_context_only_and_recovery():
    with open_board() as p:
        mock(p)
        main=p.locator(".con-input")
        main.fill("전송하지 않을 초안")
        p.locator(".cr-ask").click()
        p.locator("[data-cr-provider=claude]").click()
        assert not p.packets
        source = p.locator("#cr-select")
        assert source.input_value()=="b0"
        q=p.locator(".cr-form textarea")
        q.fill("한글")
        q.dispatch_event("keydown",{"key":"Enter","isComposing":True})
        assert not p.packets
        q.press("Shift+Enter")
        p.keyboard.type("y1n?")
        q.press("Enter")
        p.wait_for_selector(".cr-reply")
        assert p.packets==[dict(question="한글\ny1n?",history=[],selected_request="두 번째 요청",selected_answer=ALPHA[1]["answer"])]
        assert not p.locator(".cr-reply img").count()
        assert "img" in p.locator(".cr-reply").inner_text()
        q.fill("후속 질문")
        source.select_option("a0")
        assert not p.locator(".cr-reply").count() and not q.input_value()
        source.select_option("b0")
        assert q.input_value()=="후속 질문"
        p.locator(".cr-form button").click()
        p.wait_for_function("document.querySelectorAll('.cr-reply').length===2")
        assert p.packets[-1]["history"]==[dict(question="한글\ny1n?",answer="설명 <img src=x onerror=bad()>")]
        q.fill("실패")
        q.press("Enter")
        p.wait_for_selector(".cr-error")
        assert q.input_value()=="실패"
        q.press("Escape")
        assert main.input_value()=="전송하지 않을 초안"
        assert not p.ctb_keys and not [s for s in p.ctb_requests if s.endswith("/prompt")]
        assert not p.locator("#cr-side").count()


def test_reply_after_session_switch_does_not_spill_into_another_tab():
    with open_board() as p:
        mock(p)
        p.locator(".cr-ask").click()
        q = p.locator(".cr-form textarea")
        q.fill("대기")
        q.press("Enter")
        p.wait_for_selector(".cr-wait")
        p.wait_for_timeout(80)
        assert len(p.pending)==1
        p.evaluate("window.ctbConsole.open('claude_beta')")
        p.wait_for_function("document.querySelector('.cr-request span').textContent==='별도 세션 요청'")
        p.locator(".cr-ask").click()
        q.fill("베타 초안")
        p.pending[0].fulfill(json={"answer":"알파 탭 전용"})
        p.wait_for_timeout(120)
        assert not p.locator(".cr-reply").count() and q.input_value()=="베타 초안"
        p.evaluate("window.ctbConsole.open('claude_alpha')")
        p.wait_for_function("document.querySelector('.cr-request span').textContent==='두 번째 요청'")
        p.locator(".cr-ask").click()
        assert p.locator(".cr-reply").inner_text()=="알파 탭 전용"


def test_codex_draft_and_footer_never_become_history():
    with open_board() as p:
        mock(p,turns=[],name="codex_demo",log="› 사용자가 보낸 요청\n  다음 줄\n\n• 작업 안내\n\n"+RULE+"\n› 미전송 문장\n"+RULE+"\n  GPT 6")
        p.wait_for_selector(".cr-request")
        assert p.locator(".cr-history b").inner_text()=="1"
        p.locator(".cr-request").click()
        assert p.locator(".cr-text").inner_text()=="사용자가 보낸 요청\n다음 줄"
        p.locator(".cr-toggle").click()
        assert "작업 안내" not in p.locator(".cr-page").inner_text()
        assert "미전송" not in p.locator(".cr-page").inner_text()


def test_long_output_without_terminal_marker_and_pending_turn_completion():
    with open_board() as p:
        mock(p,[turn("a",["이미 화면 위로 사라진 요청"])],log="중간 단계\n"*120)
        assert p.locator(".cr-request span").inner_text()=="이미 화면 위로 사라진 요청"
        p.locator(".cr-toggle").click()
        assert "작업 중" in p.locator(".cr-info").inner_text()
        p.read_turns["claude_alpha"]=[turn("a",["이미 화면 위로 사라진 요청"],"완료된 최종 결과")]
        p.version+=1
        p.wait_for_function("document.querySelector('.cr-page').innerText.includes('완료된 최종 결과')")
        assert "중간 단계" not in p.locator("#cr-answer").inner_text()


def test_different_results_in_a_shared_turn_keep_the_selected_request():
    with open_board() as p:
        mock(p,[turn("a",["먼저 한 요청","추가 지시"],"공통 결과")])
        p.locator(".cr-history").click()
        p.locator(".cr-entry").last.click()
        assert p.locator(".cr-request span").inner_text()=="먼저 한 요청"
        p.locator(".cr-ask").click()
        assert p.locator("#cr-select").input_value()=="a0"
        p.locator(".cr-form textarea").fill("그 이유")
        p.locator(".cr-form button").click()
        p.wait_for_selector(".cr-reply")
        assert p.packets[0]["selected_request"]=="먼저 한 요청"


def test_linked_artifacts_select_corresponding_request():
    with open_board() as p:
        items = [dict(id=t,turn=t,kind="table",title=t,origin="inline",time=1797210000000) for t in ("a","b")]
        mock(p,items=items)
        p.wait_for_selector(".rf-table-scroll")
        p.locator(".rf-prev").click()
        p.wait_for_function("document.querySelector('.cr-request span').textContent.startsWith('첫 번째 요청')")
        p.locator(".rf-close").click()
        p.wait_for_function("document.querySelector('.cr-request span').textContent.startsWith('두 번째 요청')")


def test_shell_never_shows_private_reader():
    with open_board() as p:
        p.ctb_log = "❯ 셸 비밀값\n● 출력"
        p.evaluate("""() => { window.ctbSessionAll.find(x=>x.name==='claude_alpha').shell=true;
                 window.ctbConsole.open('claude_alpha'); }""")
        p.wait_for_selector(".con-well [data-line]")
        for selector in (".cr-request",".cr-toggle",".cr-history",".cr-ask"):
            assert not p.locator(selector).is_visible()
        assert not any(url.endswith("/results") for url in p.ctb_requests)


def test_active_tab_question_mark_and_fresh_answer_arrival():
    with open_board() as p:
        waiting = turn("live",["새 요청"])
        mock(p,ALPHA+[waiting], log="› 새 요청\n• 작업을 진행하고 있습니다.")
        assert p.locator(".cr-chip-ask").count()==1
        p.locator(".cr-chip-ask").click()
        assert p.locator("#cr-side").is_visible()
        assert p.locator(".cr-form textarea").is_enabled()
        assert p.locator("#cr-select").input_value()=="live0"
        assert not p.packets
        p.locator(".cr-close").click()
        p.locator(".cr-toggle").click()
        assert "두 번째 결과" in p.locator(".cr-page").inner_text()
        p.read_turns["claude_alpha"]=ALPHA+[turn("live",["새 요청"],"최신 결과")]
        p.version+=1
        p.wait_for_function("document.querySelector('.cr-page').innerText.includes('최신 결과')")
        assert p.locator(".cr-request span").inner_text()=="새 요청"
        assert not p.ctb_keys


def test_pending_question_and_explicit_selection_do_not_include_other_output():
    with open_board() as p:
        pending = turn("r",["진행 중 요청"])
        mock(p,[pending],log="❯ 진행 중 요청\n\n● 첫 번째 중간 결과\n● 제외할 다른 결과\n"+RULE+"\n❯ 개인 초안\n"+RULE)
        p.locator(".con-input").fill("원래 초안 유지")
        p.locator(".con-well [data-line='2']").evaluate("""node=>{
            const sel=window.getSelection();
            const range=document.createRange();
            range.selectNodeContents(node);sel.removeAllRanges();sel.addRange(range);
        }""")
        p.locator(".cr-chip-ask").click()
        assert p.locator(".cr-excerpt").is_visible()
        assert not p.packets
        assert "첫 번째 중간 결과" not in p.locator(".cr-source div").text_content()
        p.locator(".cr-excerpt").click()
        assert "첫 번째 중간 결과" in p.locator(".cr-source div").inner_text()
        q=p.locator(".cr-form textarea")
        q.fill("이 수치는 뭐야?")
        q.press("Enter")
        p.wait_for_selector(".cr-reply")
        assert p.packets==[dict(model="auto",question="이 수치는 뭐야?", selected_request="진행 중 요청",
                                selected_answer="",selected_excerpt="● 첫 번째 중간 결과",context="request",history=[])]
        p.locator(".cr-excerpt").click()
        q.fill("작성하던 두 번째 질문")
        p.read_turns["claude_alpha"]=[turn("r",["진행 중 요청"],"최종 결과 도착")]
        p.version+=1
        p.wait_for_function("document.querySelector('.cr-source div').textContent.includes('최종 결과 도착')")
        assert q.input_value()=="작성하던 두 번째 질문"
        assert p.locator(".cr-reply").count()==1
        q.press("Enter")
        p.wait_for_function("document.querySelectorAll('.cr-reply').length===2")
        assert p.packets[-1]["selected_answer"]=="최종 결과 도착"
        assert "selected_excerpt" not in p.packets[-1]
        assert p.locator(".con-input").input_value()=="원래 초안 유지"
        assert not p.ctb_keys
